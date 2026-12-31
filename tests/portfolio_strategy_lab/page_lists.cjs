// What each page holds, by the part that shows it: a page that loses one says which. The pages' own cases read a full one's
// markup (workbench_today, _strategies, _verdict, _models and _prices); the walk reads the scenes' pages painted at 1280 and at
// 540, by its own check of the same name. A line is what a person finds there, where it stands, how many of it at least,
// and whether a narrow page leaves it to the row it opens.
const NARROW = true;
const DAYS = [
  ['the day before and the day after', '.day-switch > .icon-btn', 2],
  ['the days to choose from', '.day-switch .picker-trigger'],
];
const DAY = [...DAYS, ['the way to the whole report', '.button[href*="page=report"]']];
const TABLE = [
  ['a word to find a company by', '.table-look .search-input'],
  ['the order and the columns to choose, in one menu', '.table-menu'],
  ['a row that opens its company', '.is-sheet .table-open'],
];
const HOLDS = {
  overview: [...DAY,
    ['when the next update runs', '.page-daily'],
    ['its one answer, without a frame', '.page-card.is-answer > .card-led > .num'],
    ['the strategy beside the index', '[data-part="strategy"] .plot-ended.is-index'],
    ['the span its line is drawn over', '[data-part="strategy"] [data-action="strategy-span"]'],
    ['how it was judged and over which days', '[data-part="strategy"] .page-judged'],
    ['what the agent did a day, by kind', '[data-part="agent"] .plot-bar', 2],
    ['what of it is worth a look', '[data-part="agent"] .page-row'],
    ['what changed, before and after', '[data-part="changes"] .page-road'],
    ['the companies that need care, each with its reason', '[data-part="review"] .page-reason'],
    ['each card\'s way to its page', '.page-card .card-head .text-btn', 4],
  ],
  holdings: [...DAY,
    ['the review\'s verdict', '.page-standing .page-verdict'],
    ['each industry beside the whole list', '[data-part="sectors"] .page-road > i'],
    ['the ten largest together, the largest, and the risk of a day', '.page-strip .page-stat', 4],
    ['where the risk comes from', '[data-part="risk"]'],
    ['what the review came to, one state at a press', '[data-action="today-level"]', 2],
    ...TABLE,
    ['each company with its weight, its change and its review', '.is-sheet th:not(.is-least-1):not(.is-least-2)', 4],
    ['its industry and its rank', '.is-sheet th:is(.is-least-1, .is-least-2)', 2, NARROW],
  ],
  rebalance: [...DAY,
    ['the turnover and the four kinds of change, each with its rule', '.page-strip .page-stat-note', 5],
    ['what each industry held before and holds now', '[data-part="sectors"] .page-road'],
    ['one kind of change at a press', '[data-action="today-kind"]', 5],
    ...TABLE,
    ['each company with what was done, its weight before and now, and how far', '.is-sheet th:not(.is-least-1):not(.is-least-2)', 4],
    ['why each was changed', '.is-sheet td.is-text.is-least-2, .is-sheet .table-under', 2],
    ['its industry', '.is-sheet th.is-least-2', 1, NARROW],
    ['the line from before to now', '.is-sheet th.is-least-1', 1, NARROW],
  ],
  plugins: [
    ['one kind of plugin at a press', '[data-action="plugin-kind"]', 5],
    ['a status to choose by', '.table-controls .picker-trigger'],
    ['a word to find a plugin by', '.table-look .search-input'],
    ['a kind with how many it has', '.plugin-kind .plugin-head > .num', 4],
    ['a row that opens its plugin', '.shelf-row', 8],
    ['the glyph of each', '.shelf-tile .glyph', 8],
    ['a switch where one is turned', '.shelf [role="switch"]'],
  ],
  requests: [
    ['one kind of work at a press', '[data-action="record-kind"]', 5],
    ['how it ended, to choose', '[data-table="record"] .picker-trigger'],
    ['a word or an id to find a work by', '.table-look .search-input'],
    ['a row that opens its report', '.is-sheet .table-open'],
    ['how much was done, in one quiet line', '.table-controls > .table-said'],
    ['what kind of work it was, before its name', '.is-sheet td.is-name .kind.is-tile'],
    ['what it came to, after the mark of how it ended', '.is-sheet td.is-said > .table-cell > .state-mark'],
    ['how many steps it took, and when it was done over how long it took', '.is-sheet td.is-date', 2],
  ],
  evaluation: [
    ['those that wait and those that have a word, a list each', '[data-action="evaluation-side"]', 2],
    ['each work by its kind and its name, with how many of its tests passed', '.reader-row .reader-figure'],
    ['the three words, one press each', '[data-action="evaluation-word"]', 3],
    ['room for a sentence', '#evaluationSaid'],
    ['what the work is', '.panel-about .kv', 2],
  ],
  experience: [
    ['the lessons and the standing directions, a tab each', '[data-action="learned-kind"]', 2],
    ['how much was learned from how much, each number a press', '.learned-sum > button', 4],
    ['the lessons by how they stand', '[data-action="learned-side"]', 5],
    ['each lesson whole, with its state', '.reader-row.is-whole .kind'],
    ['where the lesson came from', '.panel-about .kv'],
  ],
  'tool-counts': [
    ['the days to choose from', '[data-action="counts-span"]', 3],
    ['the calls, and each way one was refused, a figure each', '.page-strip .page-stat', 5],
    ['a row that opens its tool', '.is-sheet .table-open'],
    ['the tools nobody used', '.page-note'],
  ],
  'work-counts': [
    ['the days to choose from', '[data-action="counts-span"]', 3],
    ['what was finished a day, by kind', '[data-part="agent"] .plot-bar', 2],
    ['the calls refused in each work', '[data-part="refused"]'],
    ['how long a work took, and why one stopped', '.page-cards [data-table]', 2],
    ['what the agents used', '[data-part="usage"]'],
  ],
  members: [
    ['the members and the skills, one kind at a press', '[data-action="member-kind"]', 2],
    ['each by its mark and its name', '.shelf-row .shelf-tile', 2],
    ['what each does, in one sentence', '.shelf-words > small', 2],
    ['how many works it took part in', '.shelf-end'],
  ],
  'portfolio-studies': [
    ['what was asked', '.page-asked'],
    ['how many were tried and how many passed, with the strongest', '.page-strip .page-stat', 3],
    ['the strongest one\'s t value and how it stands to the mark', '[data-part="t"] .card-led'],
    ['every try by its t value, against the mark each has to pass today', '[data-part="t"] .plot-spot', 2],
    ['the line that led to the strongest through three or more', '[data-part="t"] .plot-way'],
    ['which research, to choose', '[data-table="tries"] .picker-trigger'],
    ['one state at a press', '[data-action="tries-show"]', 3],
    ['each try with how it was judged, its excess and its t value', '.is-sheet th:not(.is-least-1):not(.is-least-2)', 4],
  ],
  'alpha-compare': [
    ['which is the base, and who stands beside it', '.beside-bar .beside-one'],
    ['their courses over the days they share', '[data-part="line"] .plot-line', 2],
    ['what the picture shows, at a press', '[data-action="beside-draws"]', 3],
    ['a row a measure', '[data-part="measures"] .is-sheet td.is-name', 5],
    ['a row a year', '[data-part="years"] .is-sheet td.is-name', 2],
  ],
  factor: [
    ['what was asked', '.page-asked'],
    ['how many were tested, with the strongest', '.page-strip .page-stat', 3],
    ['how many passed, and how the highest stands to the mark', '[data-part="t"] .card-led'],
    ['up to when it was measured and what is kept for a last test', '.page-strip .page-stat .hint'],
    ['every factor by its t value and how much it separates', '[data-part="t"] .plot-spot', 2],
    ['the line each has to pass', '[data-part="t"] .plot-since'],
    ['which test, to choose', '[data-table="factors"] .picker-trigger'],
    ['one state at a press', '[data-action="factors-show"]', 3],
    ['each factor with its IC, its spread and its t value', '.is-sheet th:not(.is-least-1):not(.is-least-2)', 4],
  ],
  strategies: [
    ['how it has gone since it went to work', '[data-part="since"]'],
    ['how it was judged and over which days', '.page-standing .page-judged'],
    ['what it does, in words', '.page-said'],
    ['its figures', '.page-strip .page-stat', 4],
    ['its course beside the index, and its falls', '[data-part="line"] .plot-field', 2],
    ['the span it is drawn over', '[data-part="line"] [data-action="strategy-span"]'],
    ['each year, each month and each day it ran', '[data-action="strategy-by"]', 3],
    ['the way to what it holds', '.page-title [href*="page=portfolio"]'],
    ['its last rebalances', '[data-part="recent"] .table-open'],
    ['the largest it holds now', '[data-part="holds"] .table-open'],
    ['its rule and what trading takes, at the right', '.panel-about .panel-group', 2],
  ],
  evidence: [...DAYS,
    ['how much of the holdings the review read', '.page-title .page-standing'],
    ['the reviewer\'s own words', '.risk-said'],
    ['how the book stands, each state with its count at a press', '[data-action="verdict-reach"]', 3],
    ['what the risks are about, each kind with its count at a press', '.risk-kinds [data-action="verdict-topic"]', 2],
    ['how much of the book those shown are', '.risk-share'],
    ['the companies to look at, each to read', '.reader-row', 2],
    ['how heavy each risk is', '.reader-row .heavy-mark', 2],
    ['what each is about', '.reader-row .reader-under > .kind', 2],
    ['how much of the book each is', '.reader-row .reader-figure', 2],
    ['the one that is read: the risk, the price since, and the filing that says it', '.reader-one .risk-part', 3],
    ['its price with the day the filing came in', '.reader-one .plot-since'],
    ['what it is, and how heavy with the reason', '.reader-one .panel-about .kv', 4],
  ],
  alpha: [
    ['every model trained, each to read', '.reader-row', 2],
    ['the one that is read: how it stands, and which strategy it serves', '.reader-one .reader-state .state-mark'],
    ['its figures', '.reader-one .page-strip .page-stat', 4],
    ['its rank IC month by month, and what each tenth of its ranking earned', '.reader-one .plot-field', 2],
    ['the factors it leans on, a bar each', '.reader-one .bar-part', 3],
    ['the companies it rates highest', '.reader-one [data-table="model-first"] td.is-name', 3],
    ['each time it was trained', '.reader-one [data-table="model-trainings"] td.is-name', 3],
    ['what it is: its method, its features, what it learns from and foretells', '.reader-one .panel-about .kv', 6],
  ],
  data: [
    ['how far the prices go, how much is in use, the years, the issues and the filings', '.page-strip .page-stat', 5],
    ['how much of the list each kind of data covers', '[data-part="kinds"] td.is-name', 6],
    ['what each gap changes', '[data-part="gaps"] .data-gaps'],
  ],
};

/* The page's own name for its list: the portfolio's address holds two. */
const listOf = (page, list = '') => (page === 'portfolio' ? list === 'changes' ? 'rebalance' : 'holdings' : page);
/* What a page does not show: `shown(at)` counts one part of it. */
const missing = (name, shown, narrow = false) => (HOLDS[name] || []).filter(([, at, n = 1, folds]) => !(narrow && folds) && shown(at) < n).map(([says]) => says);

/* Counts a part in a page's own markup, for the cases that draw no page: a place is steps of tag, class and attribute, or two
 * places by a comma. */
function countIn(nodes) {
  const step = (part) => {
    const not = [...part.matchAll(/:not\(\.([\w-]+)\)/g)].map((m) => m[1]), own = part.replace(/:not\([^)]*\)/g, '');
    const tag = /^[a-z]\w*/.exec(own)?.[0], classes = [...own.replace(/\[[^\]]*\]/g, '').matchAll(/\.([\w-]+)/g)].map((m) => m[1]);
    const attrs = [...own.matchAll(/\[([\w-]+)(\*?=)"([^"]*)"\]/g)].map((m) => m.slice(1));
    return (node) => {
      const has = new Set((node.attrs.class || '').split(/\s+/)), held = ([key, how, value]) => (how === '=' ? node.attrs[key] === value : (node.attrs[key] || '').includes(value));
      return (!tag || node.tag === tag) && classes.every((name) => has.has(name)) && !not.some((name) => has.has(name)) && attrs.every(held);
    };
  };
  const stands = (node, steps) => {
    const [last, how] = [steps.at(-1), steps.at(-2)];
    if (!step(last)(node)) return false;
    if (steps.length === 1) return true;
    const above = steps.slice(0, how === '>' ? -2 : -1);
    for (let up = node.parent; up; up = how === '>' ? null : up.parent) if (stands(up, above)) return true;
    return false;
  };
  return (at) => nodes.filter((node) => at.split(', ').some((one) => stands(node, one.split(/\s+(?![^[]*\])/)))).length;
}

module.exports = {HOLDS, listOf, missing, countIn};

// What each page holds, by the part that shows it: a page that loses one says which. The pages' own cases read a full one's
// markup (workbench_today, _strategies, _verdict, _models and _prices); the walk reads the scenes' pages painted at 1280 and at
// 540 (scripts/ui_qa/checks/page_lists.cjs). A line is what a person finds there, where it stands, how many of it at least,
// and whether a narrow page leaves it to the row it opens.
const NARROW = true;
const DAYS = [
  ['the day before and the day after', '.day-switch > .icon-btn', 2],
  ['the days to choose from', '.day-switch .picker-trigger'],
];
const DAY = [...DAYS, ['the way to the whole report', '.button[href*="page=report"]']];
const TABLE = [
  ['a word to find a company by', '.table-look .search-input'],
  ['the order and the columns to choose', '.table-menu', 2],
  ['a row that opens its company', '.is-sheet .table-open'],
];
const HOLDS = {
  overview: [...DAY,
    ['when the next update runs', '.page-daily'],
    ['the strategy beside the index', '[data-part="strategy"] .plot-said > .is-index'],
    ['the span its line is drawn over', '[data-part="strategy"] [data-action="strategy-span"]'],
    ['how it was judged and over which days', '[data-part="strategy"] .page-judged'],
    ['what the agent did', '[data-part="agent"] .page-row'],
    ['what changed, before and after', '[data-part="changes"] .page-road'],
    ['the companies that need care, each with its reason', '[data-part="review"] .page-reason'],
    ['where the money is', '[data-part="holdings"] .bar-row'],
    ['the ten largest', '[data-part="top"] .bar-row'],
    ['each card\'s way to its page', '.page-card .card-head .text-btn', 5],
  ],
  holdings: [...DAY,
    ['the review\'s verdict', '.page-standing .page-verdict'],
    ['each industry beside the whole list', '[data-part="sectors"] .bar-track > .is-beside'],
    ['the ten largest beside the day before', '[data-part="top"] .bar-track > .is-beside'],
    ['where the risk comes from', '[data-part="risk"]'],
    ['what the review came to, one state at a press', '[data-action="today-level"]', 2],
    ...TABLE,
    ['each company with its weight, its change and its review', '.is-sheet th:not(.is-least-1)', 4],
    ['its industry and its rank', '.is-sheet th.is-least-1', 2, NARROW],
  ],
  rebalance: [...DAY,
    ['the turnover and the four kinds of change, each with its rule', '.page-strip .page-stat-note', 5],
    ['what each industry held before and holds now', '[data-part="sectors"] .page-road'],
    ['one kind of change at a press', '[data-action="today-kind"]', 5],
    ...TABLE,
    ['each company with why, its weight before and now, and how far', '.is-sheet th:not(.is-least-1)', 4],
    ['its industry and the line from before to now', '.is-sheet th.is-least-1', 2, NARROW],
  ],
  requests: [
    ['one kind of work at a press', '[data-action="record-kind"]', 5],
    ['how it ended, to choose', '[data-table="record"] .picker-trigger'],
    ['a word or an id to find a work by', '.table-look .search-input'],
    ['a row that opens its report', '.is-sheet .table-open'],
    ['what kind of work it was and what was asked', '.is-sheet .table-under'],
    ['what it came to', '.is-sheet td.is-wide > .table-cell'],
    ['how it ended', '.is-sheet td.is-ended .state-mark'],
    ['when', '.is-sheet td.is-date'],
  ],
  'portfolio-studies': [
    ['what was asked', '.tries-question'],
    ['how many were tried and how many passed, with the strongest', '.page-strip .page-stat', 3],
    ['every try by its t value, under the mark that rises with them', '[data-part="t"] .plot-spot', 2],
    ['the way each came from another', '[data-part="t"] .plot-way'],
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
    ['what was asked', '.tries-question'],
    ['how many were tested and how many passed, with the strongest', '.page-strip .page-stat', 3],
    ['every factor by its t value, a row a family, and the mark', '[data-part="t"] .plot-spot', 2],
    ['which test, to choose', '[data-table="factors"] .picker-trigger'],
    ['one state at a press', '[data-action="factors-show"]', 3],
    ['each factor with its IC, its spread and its t value', '.is-sheet th:not(.is-least-1):not(.is-least-2)', 4],
  ],
  strategies: [
    ['how it was judged and over which days', '.page-standing .page-judged'],
    ['what it does, in words', '.page-said'],
    ['its figures', '.page-strip .page-stat', 4],
    ['its course beside the index, and its falls', '[data-part="line"] .plot-field', 2],
    ['the span it is drawn over', '[data-part="line"] [data-action="strategy-span"]'],
    ['each year, each month and each day it ran', '[data-action="strategy-by"]', 3],
    ['the way to what it holds', '.page-title [href*="page=portfolio"]'],
  ],
  evidence: [...DAYS,
    ['how much of the holdings the review read', '.page-title .page-standing'],
    ['the reviewer\'s own words', '.risk-said'],
    ['each state with its count', '.page-strip .page-stat', 5],
    ['what the risks are about, by weight', '[data-part="topics"] .bar-row'],
    ['one state at a press', '[data-action="verdict-reach"]', 3],
    ...TABLE,
    ['each company with its risk and its weight', '.is-sheet th:not(.is-least-1):not(.is-least-2)', 3],
    ['what the risk is about', '.is-sheet th.is-least-2', 1, NARROW],
    ['the filing that says it', '.is-sheet th.is-least-1', 1, NARROW],
  ],
  alpha: [
    ['how it stands and when it was last trained', '.page-title .page-standing'],
    ['what it does, in words', '.model-said'],
    ['its rank IC, month by month', '[data-part="ic"] .plot-field'],
    ['its last six months beside every name\'s', '[data-part="trend"] .plot-field'],
    ['what the names it puts first earned above the rest', '[data-part="excess"] .plot-field'],
    ['every model trained, each to open', '[data-part="models"] .table-open'],
  ],
  data: [
    ['how far the prices go, how much is in use, the years, the issues and the filings', '.page-strip .page-stat', 5],
    ['how much of the list each kind of data covers', '[data-part="kinds"] .bar-row', 6],
    ['what each gap changes', '[data-part="gaps"] .data-gaps'],
  ],
};

/* The page's own name for its list: the portfolio's address holds two. */
const listOf = (page, list = '') => (page === 'portfolio' ? list === 'changes' ? 'rebalance' : 'holdings' : page);
/* What a page does not show: `shown(at)` counts one part of it. */
const missing = (name, shown, narrow = false) => (HOLDS[name] || []).filter(([, at, n = 1, folds]) => !(narrow && folds) && shown(at) < n).map(([says]) => says);

/* Counts a part in a page's own markup, for the cases that draw no page: a place is steps of tag, class and attribute. */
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
  return (at) => nodes.filter((node) => stands(node, at.split(/\s+(?![^[]*\])/))).length;
}

module.exports = {HOLDS, listOf, missing, countIn};

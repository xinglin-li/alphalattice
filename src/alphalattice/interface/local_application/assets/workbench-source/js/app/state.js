/* Product state and shared constants. One state object owns the interaction prototype; the task,
 * evidence and review engines keep their own stores (see engines/) and are read through views. */
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
/* The page scrolls inside its panel (`#lane`), never the window: the one reader and the one writer of its place. */
const lanePlace = () => { const lane = $('#lane'); return {x: lane?.scrollLeft || 0, y: lane?.scrollTop || 0}; };
const laneTo = ({x = 0, y = 0} = {}) => $('#lane')?.scrollTo?.({left: x, top: y, behavior: 'instant'});
const clone = (value) => JSON.parse(JSON.stringify(value));

/* Interaction registries: data-action → handler, and element id → input/change handler. */
const ACTIONS = {};
const ON_INPUT = {};
const ON_CHANGE = {};

const THEMES = ['follow', 'light', 'dark'];
const THEME_ALIASES = {silver: 'light', titanium: 'light', emerald: 'light', ruby: 'light', obsidian: 'dark'};

/* Page id → [primary section label, page title, primary navigation group] */
const ROUTES = {
  overview: ['workbench.nav.overview', 'workbench.nav.overview', 'overview'],
  data: ['Data & Workspace', 'Data maintenance', 'data'],
  issues: ['Data & Workspace', 'workbench.page.data_issues', 'data'],
  inputs: ['Data & Workspace', 'workbench.page.inputs_title', 'data'],
  storage: ['Data & Workspace', 'workbench.page.storage', 'settings'],
  strategies: ['Portfolio', 'workbench.nav.strategies', 'portfolio'], // a card a strategy
  lab: ['Research Lab', 'New experiment', 'lab'],
  factor: ['Research Lab', 'Factor screening', 'lab'],
  foundation: ['Research Lab', 'Research Foundation', 'lab'],
  alpha: ['Research Lab', 'Alpha modeling', 'lab'],
  portfolio: ['Portfolio', 'workbench.page.holdings_holdings', 'portfolio'],
  'portfolio-studies': ['Portfolio', 'workbench.page.portfolio_studies', 'portfolio'],
  compare: ['Portfolio', 'Compare', 'portfolio'],
  'alpha-compare': ['Research Lab', 'Compare', 'lab'],
  plugins: ['plugins.label.title', 'plugins.label.title', 'plugins'], // what the product is made of
  'tool-counts': ['plugins.label.title', 'workbench.page.tool_counts', 'plugins'], // how each tool's calls went
  'feature-research': ['Research Lab', 'Features', 'lab'],
  features: ['Research Lab', 'Research-local formulas', 'lab'], // the product's Local Feature (2026-09-25): reached from the Lab, a Task or its address
  goals: ['Goals', 'Goals', 'goals'],
  goal: ['Goals', 'Timeline', 'goals'], // a goal's three folders, its tabs while it is chosen
  'goal-conversation': ['Goals', 'Conversation', 'goals'],
  'goal-results': ['Goals', 'Results', 'goals'],
  cases: ['Goals', 'Goals', 'goals'], // the research case page's old addresses open their goal
  books: ['Evidence & CRO', 'Books', 'evidence'],
  evidence: ['Evidence & CRO', 'workbench.page.evidence', 'evidence'],
  'evidence-stream': ['Evidence & CRO', 'workbench.page.evidence_stream', 'evidence'],
  'evidence-reading': ['Evidence & CRO', 'Reading', 'evidence'], // the reading workbench
  report: ['Evidence & CRO', 'Report & delivery', 'evidence'],
  handoff: ['Evidence & CRO', 'Review', 'evidence'], // the page's one word
  requests: ['History', 'History', 'history'], // what was asked, one list
  'work-counts': ['History', 'workbench.page.work_counts', 'history'], // how the works went, in figures
  evaluation: ['Agent', 'workbench.nav.evaluation', 'gavel'], // the finished works, and what the person says of each
  experience: ['Agent', 'workbench.nav.experience', 'bulb'], // what the agents learned, and what the person asked of every research
  members: ['Agent', 'workbench.nav.team', 'team'], // who does the research, and by which instructions
  history: ['History', 'workbench.page.history', 'history'], // every saved record
  team: ['Team', 'Conversation', 'team'],
  'team-committee': ['Team', 'Committee', 'team'],
  'team-participants': ['Team', 'Participants', 'team'],
  'team-outputs': ['Team', 'Outputs', 'team'],
  'team-evidence': ['Team', 'Product record', 'team'],
  'team-sessions': ['Team', 'Sessions', 'team'],
  tasks: ['Tasks', 'Tasks', 'history'],
  advanced: ['Advanced', 'Governance & validation', 'sliders'],
  settings: ['Settings', 'Settings', 'settings'],
  upgrade: ['Settings', 'workbench.page.settings_version', 'settings'], // R1: what the installed code changed; reached from Home's decision and the workspace popover
  kit: ['Settings', 'Component workshop', 'kit'],
};
/* Routes a reader never meets in the navigation or Quick Open. */
const HIDDEN_ROUTES = new Set(['kit', 'features', 'upgrade', 'cases', 'books']); // features: a composer needs its input, so it opens from the Lab, a Task or an address

/* Reading profile per page: interior typography and rhythm only; the outer frame is shared. */
const READING_ROLES = {
  overview: 'operations', data: 'operations', issues: 'operations', inputs: 'operations', storage: 'operations',
  strategies: 'analysis', lab: 'analysis', factor: 'analysis', foundation: 'analysis', alpha: 'analysis', portfolio: 'analysis', compare: 'analysis', 'portfolio-studies': 'analysis',
  'alpha-compare': 'analysis', 'feature-research': 'analysis', goals: 'analysis', goal: 'analysis', 'goal-conversation': 'analysis', 'goal-results': 'analysis', cases: 'analysis', books: 'analysis', features: 'analysis',
  evidence: 'analysis', 'evidence-stream': 'analysis', 'evidence-reading': 'analysis', report: 'analysis', requests: 'analysis', 'work-counts': 'analysis', 'tool-counts': 'analysis', evaluation: 'analysis', experience: 'analysis', history: 'analysis', handoff: 'analysis',
  tasks: 'operations', advanced: 'operations', settings: 'operations', upgrade: 'operations',
};
/* A tool's page stands in the section of the page it is listed under. */
for (const {id, after, word} of TOOL_PAGES) {
  ROUTES[id] = [ROUTES[after][0], word, ROUTES[after][2]];
  READING_ROLES[id] = 'analysis';
}
const readingRole = () => READING_ROLES[app.page] || 'operations';

/* Status vocabulary: key → [label, icon, tone, meaning]. Labels are translated when rendered. */
/* The state table (STATES) and its readers live in status.js. */


/* Pages that read back a saved object; they keep their own input and book. */
const SAVED_VIEWS = new Set(['factor', 'foundation', 'portfolio', 'compare', 'evidence', 'report']);

const app = {
  page: 'overview',
  theme: 'follow',
  workspace: Data.workspace(),
  empty: false,
  input: '',
  session: '',
  book: '',
  analysis: '',
  mode: 'yaml',
  chart: 'indexed',
  plan: null,
  declaration: null,
  yaml: '',
  decisionSaved: false,
  foundationSaved: false,
  historyQuery: '',
  historyKind: 'all',
  historySort: 'source',
  compareOther: '',
  issuesDecision: null,
  cleared: false,
  firstRun: {name: 'New Research', path: 'D:/AlphaLattice/new-research'},
  tasks: [],
  inputs: [],
  freeze: false,
  labTask: null,
  labTaskYaml: null,
  listContext: null,
  reviewTab: 'scope',
  reviewItem: 'mapping',
};

/* ---- research declaration ---- */
function defaults() {
  return {kind: 'portfolio.policy-development', input: app.input, names: 40, sleeves: 3, exit: 70, cost: 5, seed: 20260816};
}
function dumpYaml(d) {
  const head = `experiment:\n  kind: ${d.kind}\n  research_input: ${d.input}\n  determinism:\n    seed: ${d.seed}\n    thread_limit: 1\n`;
  if (!d.kind.startsWith('portfolio')) return head + `  parameters:\n    sample_method: fixed_design_example\n# Method-specific product schemas were not supplied.\n`;
  return head + `  portfolio:\n    names_per_sleeve: ${d.names}\n    sleeve_count: ${d.sleeves}\n    exit_rank: ${d.exit}\n    cost_bps_per_side: ${d.cost}\n    unavailable_return_handling: quarantine_listings\n`;
}
app.declaration = defaults();
app.yaml = dumpYaml(app.declaration);

/* ---- context accessors ---- */
function input() {
  {
    if(LiveStudy.pages.has(app.page)){
      const source=LiveStudy.context();
      return Data.inputs().find(v=>v.id===source?.input_id&&v.binding_hash===source?.input_binding_hash)
        || {id:source?.input_id || '',name:source?.input_id || '',date: ''};
    }
    if(app.page==='lab') {
      const draft=LiveResearch.context();
      return Data.inputs().find(v=>v.id===draft.input_id && v.binding_hash===draft.input_binding_hash)
        || {id:draft.input_id || '',name:draft.input_id || '',date: ''};
    }
    const subject = Data.subject();
    return app.inputs.find((x) => x.id === (subject?.input_id || app.input) && (!subject || x.binding_hash === subject.input_hash))
      || {id: subject?.input_id || app.input || '', name: subject?.input_id || app.input || '', date: ''};
  }
}
const viewBook = () => Data.subject()?.task_id || '';
const viewSession = () => Data.subject()?.session || '';
const openTaskCount = () => Data.actionableTasks().length;

function currentContext() {
  if (LiveStudy.pages.has(app.page))return {page:app.page,workspace:Data.workspace(),study:LiveStudy.context(),claim:'SAVED_RESEARCH_NOT_CURRENT_AUTHORITY'};
  if (LiveReview.pages.has(app.page)) return {page:app.page,workspace:Data.workspace(),review:(LiveVerdict.shows() ? LiveVerdict : LiveReview).context(),claim:'EVIDENCE_AND_REVIEW_NOT_TRADE_AUTHORITY'};
  if (app.page==='lab') return {page:app.page,workspace:Data.workspace(),declaration:LiveResearch.context(),claim:'DECLARATION_AND_PREVIEW_NOT_EXECUTION'};
  return {page: app.page, workspace: Data.workspace(), subject: Data.subject(), claim: Data.notice()};
}

/* ---- viewer preferences (theme, language, comfort) ---- */
const PREF_KEY = 'alphalattice.workstation.viewer.v4';
function readPreference(key) {
  try {
    return JSON.parse(localStorage.getItem(PREF_KEY) || '{}')[key];
  } catch {
    return null;
  }
}
function savePreference(key, value) {
  try {
    const prefs = JSON.parse(localStorage.getItem(PREF_KEY) || '{}');
    prefs[key] = value;
    localStorage.setItem(PREF_KEY, JSON.stringify(prefs));
  } catch {
    /* Restricted file:// storage: keep this session's preference in memory only. */
  }
}

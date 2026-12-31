/* A set of versions: one strategy tried with other values in its lines, named together before the first ran. The research log
 * holds it as one row; opened, it is one table, a row a version in the order they were named, with a column for each line that
 * varies beside what the version came to. */
const LiveVersions = (() => {
  const word = (key, slots) => t('workbench.page.versions_' + key, slots), {say, share, plain, alike} = Researches;
  const LINES = 4; // so many lines have a column at once; the rest a reader brings in
  /* Where a version stands: its verdict of today, or what keeps it from one. */
  const STANDS = {refused: 'stopped', failed: 'stopped', unread: 'lost', running: 'running', waiting: 'queued', never_ran: 'none', cut_short: 'none'};
  const kindOf = (x) => STANDS[x.state] || Researches.kindOf(x), judged = (x) => x.state === 'judged';
  const open = ({done, of}) => done < of;
  /* What came of it: how many passed, and while some have not run how many were judged and when the last ends. */
  const soFar = (set) => word('so_far', {done: count(set.done), of: count(set.of)});
  const told = (set) => [open(set) ? soFar(set) : Researches.tally(set.of, set.passed), set.ends_at && word('until', {at: exactly(set.ends_at)})].filter(Boolean).join(' \u00b7 ');
  const stood = (set) => set.passed ? 'passed' : open(set) ? set.ends_at === undefined ? 'none' : set.rows.some((x) => x.state === 'running') ? 'running' : 'queued' : 'failed';
  /* What a reader must know of one row: why it did not run, that its verdict is an earlier one, or that its bar was set again when
   * the set was ended with versions that never began. */
  const noted = (x) => x.state === 'refused' ? word('refused') : x.state === 'failed' ? LiveTries.whyNot(x) : x.judged_before ? word('before')
    : x.files_counted_first ? word('sealed_again', {first: count(x.files_counted_first), files: count(x.files_counted)}) : '';
  const years = (x) => judged(x) ? Researches.years(x.from, x.to) : '';
  /* The excess with its error, which says how far luck alone moves it. */
  const excess = (x) => judged(x) ? html`${Researches.excess(x)}${x.lead.error ? html` <small>\u00b1${plain(x.lead.error)}</small>` : ''}` : '';
  const valued = (value) => value === undefined ? undefined : Number.isFinite(Number(value)) ? Number(value) : value;
  /* The list each runs on, which the Host says only where they run on several: then none of them stands first. */
  const LIST = 'universe', OWN = 'us-current-index-research', apart = (set) => set.rows.some((x) => x.varies[LIST]);
  const listOf = (x) => x.varies[LIST] === OWN ? word('own_list') : x.varies[LIST];
  function table(set, goal) {
    const lines = [...new Set(set.rows.flatMap((x) => Object.keys(x.varies)))].filter((line) => line !== LIST);
    const vary = (line, i) => ({key: 'line-' + line, word: set.lines[line], width: 'number', off: i >= LINES, say: (x) => x.said[line], by: (x) => valued(x.varies[line])});
    const figure = (key, name, of, least) => ({key, word: name, width: 'number', least, say: (x) => judged(x) ? of(x) : '', by: (x) => x[key]});
    return DataTable.render('versions-' + set.set, {label: word('table'), rows: set.rows, key: (x) => String(x.number), plain: true, under: noted,
      open: (x) => judged(x) ? {page: 'portfolio-studies', extra: {goal, card: x.trial, part: ''}} : null,
      columns: [{key: 'name', word: word('name'), say: (x) => x.title}, {key: 'state', word: say('ended'), width: 'state', say: (x) => Board.kind('result', kindOf(x))}, ...(apart(set) ? [{key: 'list', word: word('list'), say: listOf}] : []), ...lines.map(vary),
        {key: 'excess', word: say('excess'), width: 'figures', sum: alike(set.rows, years), say: excess, by: (x) => Researches.excessOf(x)?.part},
        figure('deepest_fall', say('fall'), (x) => share(x.deepest_fall), 1), figure('costs_a_year', say('cost'), (x) => plain(x.costs_a_year, 2), 2), figure('cash', word('cash'), (x) => plain(x.cash), 2)]});
  }
  /* What came of it in the Host's words over the table, and what must be known to read the table under it. */
  const section = (set, goal, title = word('table')) => Panel.section(title, html`${set.in_words.map((one) => html`<p>${one}</p>`)}${table(set, goal)}${set.notes.map((one) => html`<p class="page-note">${one}</p>`)}`, {ic: 'branch', n: set.rows.length});
  /* The tries that stand in a set, under it and not beside it. */
  const under = (sets) => new Set(sets.flatMap((set) => set.rows.map((x) => x.trial)));
  return {told, soFar, open, apart, stood, section, under};
})();

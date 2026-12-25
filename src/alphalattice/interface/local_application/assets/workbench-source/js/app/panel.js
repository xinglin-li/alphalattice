/* A thing opened: it slides in over the page from its right edge, and the table it was opened from stays where it was. The
 * address names it (`card`), so a link, a reload and the browser's way back keep it; its arrows, and the left and right arrow
 * keys, go to the row above and the row below, and Escape closes it.
 *
 *   Panel.follow({tables: ['tries'], list: [keys], read: (key) => ({name, state, measures: [[name, value, tone]], tools, body})})
 *
 * A page says so each time it is drawn: the tables the arrows go through (`list`: the keys of a list that is no table), and
 * what a key opens; `read` gives nothing for one it does not hold. A body is `Panel.parts(steps, one)`,
 * `Panel.facts(groups)` or the page's own markup. */
const Panel = (() => {
  const say = (key, slots) => t('workbench.page.panel_' + key, slots);
  let now = null, drawn = '', from = ''; // what the page follows, what stands drawn, and the arrow that was pressed
  function follow(what) {
    now = {...what, page: app.page};
    queueMicrotask(sync);
    return '';
  }
  const tableOf = (key) => (now?.tables || []).find((id) => DataTable.has(id, key));
  const near = (key, by) => { const table = tableOf(key), at = now?.list?.indexOf(key) ?? -1; return table ? DataTable.near(table, key, by) : at < 0 ? '' : now.list[at + by] || ''; };

  /* ---- its head: the arrows, its name, its state and its measures, on one line ---- */
  const arrow = (by, word, key) => btnAttrs(icon(by < 0 ? 'above' : 'below'), 'panel-step', String(by), 'icon-btn compact', html`aria-label="${say(word)}" data-tip="${say(word)}"${tableOf(key) || now?.list?.includes(key) ? '' : ' disabled'}`);
  const measure = ([name, value, tone = '']) => html`<div><dt>${name}</dt><dd class="num ${tone}">${value}</dd></div>`;
  const headOf = (thing, key) => ({
    title: thing.name, kind: '', tabs: null,
    lead: html`<span class="panel-arrows">${arrow(-1, 'above', key)}${arrow(1, 'below', key)}</span>`,
    facts: html`${thing.state ? html`<span class="panel-state">${thing.state}</span>` : ''}${thing.measures?.length ? html`<dl class="panel-measures">${thing.measures.map(measure)}</dl>` : ''}`,
    tools: thing.tools || '',
  });
  function sync() {
    if (now?.page !== app.page) return;
    const key = Board.opened(), thing = key ? now.read(key) : null, open = Window.inspectorMode() === 'thing';
    if (!thing) { if (open) Window.closeInspector(false); return; }
    const head = headOf(thing, key), body = html`${thing.body}`, markup = markupOf([key, head.title, head.lead, head.facts, head.tools, body]);
    if (open && markup === drawn) return;
    drawn = markup;
    if (open && Window.openedBy('card', key)) { Window.redrawInspector(head, body); Board.markCut(); return; }
    const closed = () => { drawn = ''; if (now?.page === app.page && Board.opened() === key) { replaceHash({card: '', part: ''}); patchMain(); } };
    Window.openInspector({mode: 'thing', ...head, body, by: ['card', key], onClose: closed});
    Board.markCut();
    if (from) document.querySelector(`#inspector [data-action="panel-step"][data-value="${from}"]`)?.focus({preventScroll: true});
    from = '';
  }
  /* The row above or below takes its place; the address keeps one entry for all of them. */
  function step(by) {
    const next = near(Board.opened(), Number(by));
    if (!next) return;
    from = String(by);
    replaceHash({card: next, part: ''});
    patchMain();
    document.querySelector(`#main tr[data-key="${CSS.escape(next)}"]`)?.scrollIntoView({block: 'nearest'});
  }

  /* A field that is typed in keeps its keys, and so does a menu that is open. */
  function keys(e) {
    const by = {ArrowLeft: '-1', ArrowRight: '1'}[e.key];
    if (!by || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || Window.inspectorMode() !== 'thing' || e.target.closest?.('input, textarea, select, [contenteditable], [role=menu]')) return false;
    step(by);
    return true;
  }

  /* ---- what stands in it ---- */
  /* Two parts: its steps at the left, and at the right the one that is chosen. */
  const parts = (steps, one) => html`<div class="panel-parts"><nav class="panel-side">${steps}</nav><div class="panel-main">${one}</div></div>`;
  const part = () => hashParams().get('part') || '';
  function choose(key) { replaceHash({part: key}); patchMain(); }
  /* Its steps as a tree, each with its time in grey. `all`: {key, ic, name, time, deep, kind}, `deep` how far in it stands and
   * `kind` its state, which its icon wears as in a table. */
  const tree = (label, all, chosen) => html`<ol class="panel-tree" aria-label="${label}">${all.map((x) => html`<li style="--deep:${x.deep || 0}">${btnAttrs(html`${icon(x.ic || 'list')}<span class="panel-step"><span data-tip="@overflow">${x.name}</span>${x.time ? html`<small class="num">${x.time}</small>` : ''}</span>`, 'panel-part', x.key, `panel-node${x.kind ? ' is-' + x.kind : ''}`, x.key === chosen ? 'aria-current="step"' : '')}</li>`)}</ol>`;
  /* Facts in groups, each under its title: a grey name at the left, its value at the right. `groups`: {title, rows: [[name, value]]}. */
  const facts = (groups) => html`${groups.filter((x) => x?.rows.length).map(({title, rows}) => section(title, kv(rows)))}`;
  const section = (title, body) => html`<section class="panel-section"><h3>${title}</h3>${body}</section>`;
  return {follow, step, keys, parts, part, choose, tree, facts, section};
})();

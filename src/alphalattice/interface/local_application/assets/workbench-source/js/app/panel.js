/* A thing opened: it slides in over the page from its right edge and leaves a strip of the page, so the table it was opened from
 * stays in sight. The address names it (`card`), so a link, a reload and the browser's way back keep it; its arrows, and the up
 * and down arrow keys, go to the row above and the row below, and Escape closes it.
 *
 *   Panel.follow({tables: ['tries'], list: [keys], at: 'card', read: (key) => ({kind, name, state, tools, measures, body, aside})})
 *
 * A page says so each time it is drawn: the tables the arrows go through (`list`: the keys of a list that is no table), and what
 * a key opens; `read` gives nothing for one it does not hold. On a page whose `card` names what is read on the page itself, what
 * opens over it is named by its `part` (`at`), so that it closes on what was read. Its head holds the chip of its `kind`, its name, its state and
 * what can be done with it (`tools`); under it stand two to five `measures`, [name, value, tone, note]. What it did is the
 * `body`: `Panel.section`s, or `Panel.parts(steps, one)`. What it is stands in a column at the right, `aside`: groups of
 * {title, rows: [[name, value]]}. A page has the same two columns with `Panel.beside(main, groups)`. */
const Panel = (() => {
  const say = (key, slots) => t('workbench.page.panel_' + key, slots);
  let now = null, drawn = '', from = ''; // what the page follows, what stands drawn, and the arrow that was pressed
  function follow(what) {
    now = {at: 'card', ...what, page: app.page};
    queueMicrotask(sync);
    return '';
  }
  const named = (at) => hashParams().get(at) || '';
  const tableOf = (key) => (now?.tables || []).find((id) => DataTable.has(id, key));
  const near = (key, by) => { const table = tableOf(key), at = now?.list?.indexOf(key) ?? -1; return table ? DataTable.near(table, key, by) : at < 0 ? '' : now.list[at + by] || ''; };

  /* ---- its head: the arrows, its kind, its name and its state on one line, and its measures under them ---- */
  const arrow = (by, word, key) => btnAttrs(icon(by < 0 ? 'above' : 'below'), 'panel-step', String(by), 'icon-btn compact', html`aria-label="${say(word)}" data-tip="${say(word)} ${by < 0 ? '\u2191' : '\u2193'}"${near(key, by) ? '' : ' disabled'}`);
  const measure = ([name, value, tone = '', note = '']) => html`<div><dt>${name}</dt><dd><span class="num ${tone}">${value}</span>${note ? html`<small>${note}</small>` : ''}</dd></div>`;
  const headOf = (thing, key) => ({
    title: thing.name, kind: '', tabs: null,
    lead: html`<span class="panel-arrows">${arrow(-1, 'above', key)}${arrow(1, 'below', key)}</span>${thing.kind || ''}`,
    facts: thing.state ? html`<span class="panel-state">${thing.state}</span>` : '',
    tools: thing.tools || '',
    under: thing.measures?.length ? html`<dl class="panel-measures">${thing.measures.map(measure)}</dl>` : '',
  });
  function sync() {
    if (now?.page !== app.page) return;
    const at = now.at, key = named(at), thing = key ? now.read(key) : null, open = Window.inspectorMode() === 'thing';
    if (!thing) { if (open) Window.closeInspector(false); return; }
    const head = headOf(thing, key), body = beside(thing.body, thing.aside), markup = markupOf([key, head.title, head.lead, head.facts, head.tools, head.under, body]);
    if (open && markup === drawn) return;
    drawn = markup;
    if (open && Window.openedBy('card', key)) { Window.redrawInspector(head, body); Board.markCut(); DataTable.fit(); return; }
    const closed = () => { drawn = ''; if (now?.page === app.page && named(at) === key) { replaceHash({[at]: '', part: ''}); patchMain(); } };
    Window.openInspector({mode: 'thing', ...head, body, by: ['card', key], onClose: closed});
    Inspect.viewed(document.querySelector('#inspector h2')?.firstChild?.textContent.trim());
    Board.markCut(); DataTable.fit();
    if (from) document.querySelector(`#inspector [data-action="panel-step"][data-value="${from}"]`)?.focus({preventScroll: true});
    from = '';
  }
  /* The row above or below takes its place; the address keeps one entry for all of them. */
  function step(by) {
    const next = near(named(now.at), Number(by));
    if (!next) return;
    from = String(by);
    replaceHash({part: '', [now.at]: next});
    patchMain();
    document.querySelector(`#main tr[data-key="${CSS.escape(next)}"]`)?.scrollIntoView({block: 'nearest'});
  }

  /* A field that is typed in keeps its keys, and so do a menu, a choice and a slider. */
  const KEEPS = 'input, textarea, select, [contenteditable], [aria-haspopup], [role=menu], [role=listbox], [role=slider]';
  function keys(e) {
    const by = {ArrowUp: '-1', ArrowDown: '1'}[e.key];
    if (!by || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || Window.inspectorMode() !== 'thing' || e.target.closest?.(KEEPS)) return false;
    step(by);
    return true;
  }

  /* ---- what stands in it ---- */
  /* Two parts: its steps at the left, and at the right the one that is chosen. */
  const parts = (steps, one) => html`<div class="panel-parts"><nav class="panel-side">${steps}</nav><div class="panel-main">${one}</div></div>`;
  const part = () => hashParams().get('part') || '';
  /* What opens over a page that has nothing open yet is a step back in the browser too. */
  function choose(key) { (now?.at === 'part' && !part() ? pushHash : replaceHash)({part: key}); patchMain(); }
  /* Its steps as a tree, each with its time in grey. `all`: {key, ic, name, time, deep, kind}, `deep` how far in it stands and
   * `kind` its state, which its icon wears as in a table. */
  const tree = (label, all, chosen) => html`<ol class="panel-tree" aria-label="${label}">${all.map((x) => html`<li style="--deep:${x.deep || 0}">${btnAttrs(html`${icon(x.ic || 'list')}<span class="panel-step"><span data-tip="@overflow">${x.name}</span>${x.time ? html`<small class="num">${x.time}</small>` : ''}</span>`, 'panel-part', x.key, `panel-node${x.kind ? ' is-' + x.kind : ''}`, x.key === chosen ? 'aria-current="step"' : '')}</li>`)}</ol>`;
  /* What it is, in groups parted by a line, each under its title: a grey name at the left, its value beside it. */
  const facts = (groups) => html`<div class="panel-facts">${groups.filter((x) => x?.rows.length).map(({title, rows}) => html`<section class="panel-group">${title ? html`<h3>${title}</h3>` : ''}${kv(rows)}</section>`)}</div>`;
  /* What it did beside what it is; where the two have no room side by side, the facts stand under it. */
  const beside = (main, groups) => html`<div class="panel-beside${groups?.some((x) => x?.rows.length) ? '' : ' is-alone'}"><div class="panel-main">${main}</div>${groups?.some((x) => x?.rows.length) ? html`<aside class="panel-about">${facts(groups)}</aside>` : ''}</div>`;
  /* A part of what it did: its name, how many it holds, what is `said` beside the name, its own action, and what it holds. In the
   * drawer it is a card, whose head folds it (`shut`: it starts so); one folded by hand stays so on the next thing, one that holds
   * nothing is its head alone, with a 0, and what is `said` is the answer that stands in its head while it is folded. On a page of
   * its own (`own`) it stands under its name: words plain, and a card round a table, a picture or
   * figures, and what is said always beside the name. */
  const folded = new Map();
  let paged = false;
  function own(draw) { paged = true; try { return draw(); } finally { paged = false; } }
  function section(title, body, {n = null, tools = '', said = '', shut = false} = {}) {
    const key = textOf(title), none = isBlank(body), still = none || paged, closed = !paged && (folded.get(key) ?? shut), counted = none ? n ?? 0 : n;
    const face = html`${still ? '' : icon('chevron')}<span>${title}</span>${counted === null ? '' : html`<span class="page-count num">${count(counted)}</span>`}`, told = said && (paged || closed && !none) ? html`<span class="part-said"${paged ? '' : html` data-tip="@overflow"`}>${said}</span>` : '';
    return html`<section class="panel-section${paged ? ' is-own' : ''}" aria-label="${key}"><header class="part-head"><h3>${still ? face : btnAttrs(html`${face}${told}`, 'panel-fold', key, 'part-fold', html`aria-expanded="${!closed}"`)}</h3>${still ? told : ''}${tools ? html`<span class="page-tools">${tools}</span>` : ''}</header>${none || closed ? '' : html`<div class="part-holds">${body}</div>`}</section>`;
  }
  function fold(key, button) { folded.set(key, button.getAttribute('aria-expanded') === 'true'); patchMain(); }
  return {follow, step, keys, parts, part, choose, tree, facts, beside, section, own, fold};
})();

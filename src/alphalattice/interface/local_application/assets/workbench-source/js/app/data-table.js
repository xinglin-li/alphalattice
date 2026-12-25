/* The one table of the pages: a line of controls, its rows, and how many of how many. A page gives the rows and what each
 * column says of one; the order, the words looked for, the columns put away, the rows ticked, the lines hidden and the page
 * of a long table are kept here under the table's name, so a repaint keeps them.
 *
 *   DataTable.render('tries', {
 *     label, rows,                its words for a reader, and its rows: a list, or null while they are read
 *     key: (row) => id,           a row's own name
 *     columns: [{key, word,       the first is the row's own name, which opens it
 *       say: (row) => markup,     what a row says of it; nothing draws a grey dash
 *       by: (row) => value,       what it is sorted by, where it can be
 *       width: 'number' | 'count' | 'date' | 'state' | 'judged' | 'figures' | 'wide', sum: its own summary, face: a scale in its word's place, least: 1 | 2}],
 *     open: (row) => ({page, extra}) or true, where a press opens the row in the panel (Panel.follow reads it),
 *     order: [key, up], unit, find: {word, of: (row) => words, or ask: (words) => … where the Host looks}, lead: markup, compare: action,
 *     under: (row) => words, tall: true,   a grey line under the name, and rows of two lines, none of whose columns is put away,
 *     total,                      how many rows there are where the page holds the first of them: a page turned to is drawn anew,
 *     ink: (row) => colour, eye: true, acts: (row) => [{ic, word, action, value}], empty: markup,
 *     here: the key of the row the page itself is of, plain: true for a table of a few rows, which has no controls but its
 *     `lead` and no count: its page sets its comparison (`comparison`) at the head of its card})
 *
 * A column of `least: 1` leaves a table under 640 px wide, one of `least: 2` a table under 800. `short: n` draws the first n
 * rows alone, without controls, and `way` under them. */
const DataTable = (() => {
  const tables = new Map(), LONG = 50; // the rows one page of a table holds
  const say = (key, slots) => t('workbench.page.table_' + key, slots);
  function kept(id) {
    if (!tables.has(id)) tables.set(id, {spec: null, words: '', order: '', up: false, shut: new Set(readPreference('table.' + id)?.shut), ticked: new Set(), hidden: new Set(), at: 0});
    return tables.get(id);
  }
  const split = (value) => { const at = value.indexOf(':'); return [value.slice(0, at), value.slice(at + 1)]; };
  const placeOf = (id) => document.querySelector(`[data-table="${CSS.escape(id)}"]`);

  /* ---- which rows, in which order ---- */
  const absent = (value) => value === null || value === undefined || value === '' || Number.isNaN(value);
  function arranged({spec, words, order, up}) {
    const said = words.trim().toLocaleLowerCase(), by = spec.columns.find((x) => x.key === order)?.by, way = up ? 1 : -1;
    const rows = spec.find?.of && said ? spec.rows.filter((row) => spec.find.of(row).toLocaleLowerCase().includes(said)) : [...spec.rows];
    return !by ? rows : rows.sort((a, b) => {
      const [x, y] = [by(a), by(b)];
      if (absent(x) || absent(y)) return absent(x) - absent(y); // a row without the value stands last either way
      return way * (typeof x === 'string' ? x.localeCompare(y, I18N.locale) : x - y);
    });
  }
  /* The row above or below one, in the order on screen and over its pages; nothing past either end. A row that opens on another
   * page is passed over. */
  const leaves = ({open}, row) => typeof open === 'function' && Boolean(open(row)?.page);
  function near(id, key, by) {
    const s = tables.get(id), rows = s?.spec?.rows ? arranged(s) : [], here = rows.findIndex((row) => s.spec.key(row) === key);
    let at = here + by;
    while (here >= 0 && rows[at] && leaves(s.spec, rows[at])) at += by;
    if (here < 0 || !rows[at]) return '';
    s.at = Math.floor(at / LONG);
    return s.spec.key(rows[at]);
  }
  const has = (id, key) => Boolean(tables.get(id)?.spec?.rows?.some((row) => tables.get(id).spec.key(row) === key));

  /* ---- a row ---- */
  const place = (x, i) => [i ? '' : 'is-name', x.width ? 'is-' + x.width : i ? 'is-text' : '', x.least ? 'is-least-' + x.least : ''].filter(Boolean).join(' ');
  const cell = (said) => isBlank(said) ? html`<span class="table-none" role="img" aria-label="${say('none')}">–</span>` : html`<span class="table-cell" data-tip="@overflow">${said}</span>`;
  function named(id, {spec, hidden}, row) {
    const key = spec.key(row), face = cell(spec.columns[0].say(row)), way = spec.open === true ? {} : spec.open?.(row), off = hidden.has(key);
    const opener = !way ? face : way.page ? link(face, way.page, 'table-open', way.extra) : btnAttrs(face, 'card', key, 'table-open');
    const eye = spec.eye ? btnAttrs(icon(off ? 'hidden' : 'eye'), 'table-eye', `${id}:${key}`, `icon-btn compact table-act${off ? ' is-kept' : ''}`, html`aria-pressed="${off}" aria-label="${say(off ? 'show' : 'hide')}" data-tip="${say(off ? 'show' : 'hide')}"`) : '';
    return html`<td class="is-name"><span class="table-name">${spec.ink ? html`<i class="table-dot" aria-hidden="true" style="--dot-ink:${spec.ink(row)}"></i>` : ''}${opener}${eye}</span>${spec.under ? html`<span class="table-under" data-tip="@overflow">${spec.under(row)}</span>` : ''}</td>`;
  }
  const box = (id, key, on) => html`<td class="is-box"><input type="checkbox" data-table-tick="${id}" value="${key}" aria-label="${say('choose')}"${on ? ' checked' : ''}></td>`;
  const acts = (all) => html`<td class="is-acts">${all.map((a) => btnAttrs(icon(a.ic), a.action, a.value, 'icon-btn compact table-act', html`aria-label="${a.word}" data-tip="${a.word}"`))}</td>`;
  function line(id, s, row, columns) {
    const key = s.spec.key(row), on = s.ticked.has(key);
    return html`<tr data-key="${key}"${on ? html` class="is-ticked"` : ''}${s.spec.here === key ? ' aria-current="true"' : ''}>${s.spec.compare ? box(id, key, on) : ''}${columns.map((x, i) => i ? html`<td class="${place(x, i)}">${cell(x.say(row))}</td>` : named(id, s, row))}${s.spec.acts ? acts(s.spec.acts(row)) : ''}</tr>`;
  }
  /* A row on its way: a grey bar where each cell will stand, in a row's own height. */
  const waiting = (columns, n) => Array.from({length: n}, () => html`<tr class="is-waiting" aria-hidden="true">${columns.map((x, i) => html`<td class="${place(x, i)}"><span class="ph"></span></td>`)}</tr>`);

  /* ---- the table ---- */
  function heading(id, s, x, i) {
    const on = s.order === x.key && s.spec.rows && !s.spec.short, way = s.up ? 'ascending' : 'descending';
    const face = x.face ? html`<span class="sr-only">${x.word}</span>${x.face}` : x.by && s.spec.rows && !s.spec.short ? btnAttrs(html`<span>${x.word}</span>${icon(on ? way : 'unsorted')}`, 'table-sort', `${id}:${x.key}`, 'table-order') : html`<span class="table-order"><span>${x.word}</span></span>`;
    return html`<th scope="col" class="${place(x, i)}"${on ? html` aria-sort="${way}"` : ''}>${face}${x.sum ? html`<small>${x.sum}</small>` : ''}</th>`;
  }
  function body(id, s) {
    const {rows, columns, compare, plain, tall, short = 0, way = '', unit = '', empty = ''} = s.spec, shown = columns.filter((x, i) => !i || !s.shut.has(x.key));
    if (rows && !rows.length) return empty;
    const found = rows ? arranged(s) : [], total = s.spec.total ?? found.length, pages = short ? 1 : Math.ceil(total / LONG) || 1, at = s.at = Math.min(s.at, pages - 1), here = short ? found.slice(0, short) : found.slice(at * LONG, (at + 1) * LONG);
    const ticks = Boolean(compare && rows), does = Boolean(s.spec.acts && rows);
    const cols = html`<colgroup>${ticks ? html`<col class="is-box">` : ''}${shown.map((x, i) => html`<col class="${place(x, i)}">`)}${does ? html`<col class="is-acts">` : ''}</colgroup>`;
    const head = html`<thead><tr>${ticks ? html`<td class="is-box"></td>` : ''}${shown.map((x, i) => heading(id, s, x, i))}${does ? html`<td class="is-acts"></td>` : ''}</tr></thead>`;
    const held = rows && (here.length || !total); // a page turned to waits for its rows
    const table = html`<table class="data-table is-sheet${tall ? ' is-tall' : ''}${s.ticked.size ? ' is-choosing' : ''}"${held ? '' : ' aria-busy="true"'}>${cols}${head}<tbody>${held ? here.map((row) => line(id, s, row, shown)) : waiting(shown, short || 8)}</tbody></table>`;
    const none = rows && !found.length ? html`<p class="page-none">${say('not_found')}</p>` : '';
    const turned = (by, word) => btnAttrs(icon('chevron', by < 0 ? 'is-before' : 'is-after'), 'table-page', `${id}:${at + by}`, 'icon-btn', html`aria-label="${say(word)}" data-tip="${say(word)}"${at + by < 0 || at + by >= pages ? ' disabled' : ''}`);
    const foot = short || !rows || plain && pages === 1 ? way : html`<footer class="table-foot"><span class="num">${say('count', {n: count(here.length), all: count(s.spec.total ?? rows.length), unit})}</span>${pages > 1 ? html`<span class="table-pages">${turned(-1, 'before')}<span class="num">${say('page', {n: count(at + 1), all: count(pages)})}</span>${turned(1, 'after')}</span>` : ''}</footer>`;
    return html`${table}${none}${foot}`;
  }

  /* ---- the line of controls ---- */
  /* Two or more rows ticked open beside one another. */
  const compared = ({spec, ticked}) => spec?.compare && ticked.size > 1 ? btn(html`${say('compare')} (${count(ticked.size)})`, spec.compare, [...ticked].join(','), 'button primary') : '';
  const menu = (ic, word, rows) => html`<span class="table-menu">${btnAttrs(html`${icon(ic)}<span>${word}</span>${icon('chevron')}`, 'table-menu', '', 'button', 'aria-haspopup="menu" aria-expanded="false"')}<div class="menu" role="menu" aria-label="${word}" hidden>${rows}</div></span>`;
  function controls(id, s) {
    const {columns, rows, lead = '', short, plain, find: looks} = s.spec, sorted = columns.filter((x) => x.by), more = columns.slice(1);
    if (short || plain) return plain && lead ? html`<div class="table-controls">${lead}</div>` : '';
    if (!lead && rows && !rows.length) return '';
    const word = looks && looks.word || say('look'), field = looks ? html`<label class="search-field table-look">${icon('search')}<span class="sr-only">${word}</span><input class="search-input" type="search" data-table-look="${id}" value="${s.words}" placeholder="${word}" autocomplete="off"></label>` : '';
    const order = sorted.length > 1 ? menu('descending', say('order'), sorted.map((x) => menuRow({word: x.word, checked: s.order === x.key, action: 'table-sort', value: `${id}:${x.key}`}))) : '';
    const kinds = more.length > 1 && !s.spec.tall ? menu('columns', say('columns'), more.map((x) => menuRow({word: x.word, checked: !s.shut.has(x.key), box: true, action: 'table-column', value: `${id}:${x.key}`}))) : '';
    return html`<div class="table-controls">${lead}${field}${order}${kinds}${compared(s) ? html`<span class="table-end">${compared(s)}</span>` : ''}</div>`;
  }
  function render(id, spec) {
    const s = kept(id);
    if (!s.spec && spec.order) [s.order, s.up = false] = spec.order;
    s.spec = spec;
    if (spec.rows) { const held = new Set(spec.rows.map(spec.key)); for (const set of [s.ticked, s.hidden]) for (const key of [...set]) if (!held.has(key)) set.delete(key); }
    return html`<section class="table" data-table="${id}" aria-label="${spec.label}">${controls(id, s)}<div class="table-body">${body(id, s)}</div></section>`;
  }
  /* The rows alone, drawn again where they stand: a field being typed in and an open menu keep their place. */
  function paint(id) {
    const here = placeOf(id)?.querySelector(':scope > .table-body'), held = here?.contains(document.activeElement) ? {...document.activeElement.dataset} : null;
    if (!here) return;
    here.innerHTML = html`${body(id, tables.get(id))}`;
    if (held?.action) here.querySelector(`[data-action="${held.action}"][data-value="${CSS.escape(held.value)}"]`)?.focus({preventScroll: true});
    Controls.sync();
    Window.markDetail();
  }

  /* ---- what a reader does ---- */
  function sort(value) {
    const [id, key] = split(value), s = kept(id), by = s.spec.columns.find((x) => x.key === key).by;
    s.up = s.order === key ? !s.up : typeof by(s.spec.rows[0]) === 'string'; // words from the first letter, figures from the largest
    Object.assign(s, {order: key, at: 0});
    for (const row of placeOf(id)?.querySelectorAll('.menu-row[data-action="table-sort"]') || []) row.setAttribute('aria-checked', String(row.dataset.value === value));
    paint(id);
  }
  function column(value) {
    const [id, key] = split(value), s = kept(id);
    if (!s.shut.delete(key)) s.shut.add(key);
    savePreference('table.' + id, {shut: [...s.shut]});
    app.pressed?.setAttribute('aria-checked', String(!s.shut.has(key)));
    paint(id);
  }
  function openMenu(button) { const root = button.parentElement; toggleMenu(root.querySelector('.menu'), button, {root, stay: Boolean(root.querySelector('[role=menuitemcheckbox]'))}); }
  function look(id, words) { const s = kept(id); Object.assign(s, {words, at: 0}); if (s.spec?.find?.ask) s.spec.find.ask(words); else paint(id); }
  function turn(value) {
    const [id, at] = split(value), s = kept(id);
    s.at = Number(at);
    if (s.spec.total === undefined) paint(id); else patchMain(); // the page reads the rows it turned to
    placeOf(id)?.scrollIntoView({block: 'start'});
  }
  const restart = (id) => { kept(id).at = 0; };
  /* What is ticked or hidden shows in the page's picture too, so the page is drawn again. */
  function tick(id, key, on) { kept(id).ticked[on ? 'add' : 'delete'](key); patchMain(); }
  function eye(value) { const [id, key] = split(value), {hidden} = kept(id); if (!hidden.delete(key)) hidden.add(key); patchMain(); }
  const setOf = (name) => (id) => tables.get(id)?.[name] || new Set();
  return {render, comparison: (id) => compared(kept(id)), near, has, at: (id) => kept(id).at, restart, paint, ticked: setOf('ticked'), hidden: setOf('hidden'), sort, column, openMenu, look, turn, tick, eye};
})();

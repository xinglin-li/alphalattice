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
 *       width: 'number' | 'count' | 'date' | 'state' | 'judged' | 'said' (words that go on under one another, sharing the width with the name) | 'figures' | 'wide' | 'bar' | 'rest', sum: its own summary, face: a scale in its word's place, least: 1 | 2 | 'under',
 *       under: (row) => words,    small under its figure in a table under 800 px wide, in place of the column that has left,
 *       off: true}],              one that a reader brings in from the menu
 *     open: (row) => ({page, extra}) or true, where a press opens the row in the panel (Panel.follow reads it), or {act} where
 *                                          the panel follows another field than the row's own,
 *     order: [key, up], unit, find: {word, of: (row) => words, or ask: (words) => … where the Host looks}, lead: markup,
 *     note: words,                one quiet line at the end of the controls, or under them where it does not fit,
 *     compare: action, among: (row) => whether it can stand beside others: every row, unless said,
 *     under: (row) => words,      a grey line under the name,
 *     before: (row) => markup,    the mark a row's name stands behind, where it has no dot,
 *     total,                      how many rows there are where the page holds the first of them: a page turned to is drawn anew,
 *     peek: (row) => markup,      a row's small card, while the pointer rests on it: nothing in it is pressed,
 *     ink: (row) => colour, ring: (row) => whether its dot is one, eye: true, acts: (row) => [{ic, word, action, value}], empty: markup,
 *     here: the key of the row the page itself is of, plain: true for a table of a few rows, which has no controls but its
 *     `lead` and no count: its page sets its comparison (`comparison`) at the head of its card})
 *
 * A column of `least: 1` leaves a table under 640 px wide, one of `least: 2` a table under 800, and one of `least: 'under'` stands
 * under the name in the second of the two. `short: n` draws the first n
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
  /* The row above or below one, in the order on screen and over its pages; nothing past either end. A row that does not open, or
   * opens on another page, is passed over. */
  const leaves = ({open}, row) => { const way = typeof open !== 'function' || open(row); return !way || Boolean(way.page); };
  function near(id, key, by) {
    const s = tables.get(id), rows = s?.spec?.rows ? arranged(s) : [], here = rows.findIndex((row) => s.spec.key(row) === key);
    let at = here + by;
    while (here >= 0 && rows[at] && leaves(s.spec, rows[at])) at += by;
    if (here < 0 || !rows[at]) return '';
    s.at = Math.floor(at / LONG);
    return s.spec.key(rows[at]);
  }
  /* The small card of a row, as its page has it. */
  const peek = (id, key) => { const spec = tables.get(id)?.spec, row = spec?.rows?.find((one) => spec.key(one) === key); return row && spec.peek ? spec.peek(row) : ''; };
  const has = (id, key) => Boolean(tables.get(id)?.spec?.rows?.some((row) => tables.get(id).spec.key(row) === key));

  /* ---- a row ---- */
  const place = (x, i) => [i ? '' : 'is-name', x.width ? 'is-' + x.width : i ? 'is-text' : '', x.least ? 'is-least-' + (Number(x.least) || 2) : ''].filter(Boolean).join(' ');
  const cell = (said) => isBlank(said) ? html`<span class="table-none" role="img" aria-label="${say('none')}">–</span>` : html`<span class="table-cell" data-tip="@overflow">${said}</span>`;
  /* What marks a row before its name: the dot it has in the picture (`ink`), and in the same place, under the pointer and on every
   * row once one is ticked, the box that ticks it, in the dot's colour. */
  const marked = ({compare, ink, before}) => Boolean(compare || ink || before);
  const mark = (id, {compare, among, ink, ring, before}, row, key, on) => html`<span class="table-mark"${ink ? html` style="--dot-ink:${ink(row)}"` : ''}>${ink ? html`<i class="table-dot${ring?.(row) ? ' is-short' : ''}" aria-hidden="true"></i>` : before?.(row) || ''}${compare && (among?.(row) ?? true) ? html`<input type="checkbox" data-table-tick="${id}" value="${key}" aria-label="${say('choose')}"${on ? ' checked' : ''}>` : ''}</span>`;
  const beneath = (said) => isBlank(said) ? '' : html`<span class="table-under is-narrow is-early">${said}</span>`;
  function named(id, {spec, hidden, ticked}, row, columns) {
    const narrow = columns.filter((x) => x.least === 'under').map((x) => x.say(row)).filter((said) => !isBlank(said));
    const key = spec.key(row), face = cell(spec.columns[0].say(row)), way = spec.open === true ? {} : spec.open?.(row), off = hidden.has(key);
    const opener = !way ? face : way.page ? link(face, way.page, 'table-open', way.extra) : btnAttrs(face, way.act || 'card', key, 'table-open');
    const eye = spec.eye ? btnAttrs(icon(off ? 'hidden' : 'eye'), 'table-eye', `${id}:${key}`, `icon-btn compact table-act${off ? ' is-kept' : ''}`, html`aria-pressed="${off}" aria-label="${say(off ? 'show' : 'hide')}" data-tip="${say(off ? 'show' : 'hide')}"`) : '';
    return html`<td class="${place(spec.columns[0], 0)}"><span class="table-name">${marked(spec) ? mark(id, spec, row, key, ticked.has(key)) : ''}${opener}${eye}</span>${isBlank(spec.under?.(row)) ? '' : html`<span class="table-under" data-tip="@overflow">${spec.under(row)}</span>`}${narrow.map(beneath)}</td>`;
  }
  const acts = (all) => html`<td class="is-acts">${all.map((a) => btnAttrs(icon(a.ic), a.action, a.value, 'icon-btn compact table-act', html`aria-label="${a.word}" data-tip="${a.word}"`))}</td>`;
  function line(id, s, row, columns) {
    const key = s.spec.key(row), on = s.ticked.has(key), still = typeof s.spec.open === 'function' && !s.spec.open(row); // it opens nothing
    return html`<tr data-key="${key}"${s.spec.peek ? ' data-peek' : ''}${on || still ? html` class="${on ? 'is-ticked' : 'is-still'}"` : ''}${s.spec.here === key ? ' aria-current="true"' : ''}>${columns.map((x, i) => i ? html`<td class="${place(x, i)}">${cell(x.say(row))}${beneath(x.under?.(row))}</td>` : named(id, s, row, columns))}${s.spec.acts ? acts(s.spec.acts(row)) : ''}</tr>`;
  }
  /* A row on its way: a grey bar where each word will stand, so that the row and its columns are as high and as wide as they
   * will be. */
  const bar = html`<span class="table-cell"><span class="ph"></span></span>`;
  const waiting = ({acts: does}, columns, n) => Array.from({length: n}, () => html`<tr class="is-waiting" aria-hidden="true">${columns.map((x, i) => html`<td class="${place(x, i)}">${bar}</td>`)}${does ? html`<td class="is-acts"></td>` : ''}</tr>`);

  /* ---- the table ---- */
  const sorted = (s, x) => Boolean(s.order === x.key && x.by && s.spec.rows && !s.spec.short);
  function heading(id, s, x, i) {
    const on = sorted(s, x), way = s.up ? 'ascending' : 'descending';
    const face = x.face ? html`<span class="sr-only">${x.word}</span>${x.face}` : x.by && s.spec.rows && !s.spec.short ? btnAttrs(html`<span>${x.word}</span>${icon(on ? way : 'unsorted')}`, 'table-sort', `${id}:${x.key}`, 'table-order') : html`<span class="table-order"><span>${x.word}</span></span>`;
    return html`<th scope="col" class="${place(x, i)}"${on ? html` aria-sort="${way}"` : ''}>${face}${x.sum ? html`<small data-tip="@overflow">${x.sum}</small>` : ''}</th>`;
  }
  function body(id, s) {
    const {rows, columns, plain, short = 0, way = '', unit = '', lead = ''} = s.spec, shown = columns.filter((x, i) => !i || !s.shut.has(x.key));
    const {empty = isBlank(lead) ? '' : html`<p class="page-none">${say('not_found')}</p>`} = s.spec; // what a choice above it left none of is said
    if (rows && !rows.length) return empty;
    const found = rows ? arranged(s) : [], total = s.spec.total ?? found.length, pages = short ? 1 : Math.ceil(total / LONG) || 1, at = s.at = Math.min(s.at, pages - 1), here = short ? found.slice(0, short) : found.slice(at * LONG, (at + 1) * LONG);
    const does = Boolean(s.spec.acts);
    const cols = html`<colgroup>${shown.map((x, i) => html`<col class="${place(x, i)}${sorted(s, x) ? ' is-sorted' : ''}">`)}${does ? html`<col class="is-acts">` : ''}</colgroup>`;
    const head = html`<thead><tr>${shown.map((x, i) => heading(id, s, x, i))}${does ? html`<td class="is-acts"></td>` : ''}</tr></thead>`;
    const held = rows && (here.length || !total); // a page turned to waits for its rows
    const table = html`<table class="data-table is-sheet${marked(s.spec) ? ' is-marked' : ''}"${held ? '' : ' aria-busy="true"'}>${cols}${head}<tbody>${held ? here.map((row) => line(id, s, row, shown)) : waiting(s.spec, shown, short || 8)}</tbody></table>`;
    const none = rows && !found.length ? html`<p class="page-none">${say('not_found')}</p>` : '';
    const turned = (by, word) => btnAttrs(icon('chevron', by < 0 ? 'is-before' : 'is-after'), 'table-page', `${id}:${at + by}`, 'icon-btn', html`aria-label="${say(word)}" data-tip="${say(word)}"${at + by < 0 || at + by >= pages ? ' disabled' : ''}`);
    const foot = short || !rows || plain && pages === 1 ? way : html`<footer class="table-foot"><span class="num">${say('count', {n: count(here.length), all: count(s.spec.total ?? rows.length), unit})}</span>${pages > 1 ? html`<span class="table-pages">${turned(-1, 'before')}<span class="num">${say('page', {n: count(at + 1), all: count(pages)})}</span>${turned(1, 'after')}</span>` : ''}</footer>`;
    return html`${table}${none}${foot}`;
  }

  /* ---- the line of controls ---- */
  /* Two or more rows ticked open beside one another. */
  const compared = ({spec, ticked}) => spec?.compare && ticked.size > 1 ? btn(html`${say('compare')} (${count(ticked.size)})`, spec.compare, [...ticked].join(','), 'button primary') : '';
  /* While rows are ticked the line holds what can be done with them alone: how many are compared, and the way to let them go. */
  const chosen = (id, s) => html`<div class="table-controls">${compared(s) || html`<button type="button" class="button" disabled>${say('compare')} (1)</button><span class="page-note">${say('one_more')}</span>`}${btnAttrs(icon('close'), 'table-untick', id, 'icon-btn', html`aria-label="${say('untick')}" data-tip="${say('untick')}"`)}</div>`;
  /* How the rows are shown, in one menu: a line for its columns and one for its order, each saying at the right what is chosen now,
   * and a press on either shows its choices in the menu's place. */
  const parts = (id, {spec: {columns}, shut, order}) => {
    const more = columns.slice(1), shown = more.filter((x) => !shut.has(x.key)).length, sorted = columns.filter((x) => x.by);
    return [
      more.length > 1 && {key: 'columns', ic: 'columns', now: shown === more.length ? say('all') : `${count(shown)} / ${count(more.length)}`, rows: more.map((x) => menuRow({word: x.word, checked: !shut.has(x.key), box: true, stay: true, action: 'table-column', value: `${id}:${x.key}`}))},
      sorted.length > 1 && {key: 'order', ic: 'descending', now: sorted.find((x) => x.key === order)?.word || '', rows: sorted.map((x) => menuRow({word: x.word, checked: order === x.key, action: 'table-sort', value: `${id}:${x.key}`}))},
    ].filter(Boolean);
  };
  const lines = (id, all) => all.map((x) => menuRow({ic: x.ic, word: say(x.key), note: x.now, opens: true, action: 'table-part', value: `${id}:${x.key}`}));
  function display(id, s) {
    const all = parts(id, s), [only] = all;
    if (!only) return '';
    const several = all.length > 1, ic = several ? 'sliders' : only.ic, word = say(several ? 'display' : only.key);
    const back = (x) => menuRow({ic: 'chevron', word: say(x.key), stay: true, cls: 'is-back', action: 'table-part', value: `${id}:`});
    const inside = all.length > 1 ? html`<div data-menu-part="">${lines(id, all)}</div>${all.map((x) => html`<div data-menu-part="${x.key}" hidden>${back(x)}${x.rows}</div>`)}` : only.rows;
    return html`<span class="table-menu">${btnAttrs(html`${icon(ic)}<span>${word}</span>${icon('chevron')}`, 'table-menu', '', 'button', 'aria-haspopup="menu" aria-expanded="false"')}<div class="menu" role="menu" aria-label="${word}" hidden>${inside}</div></span>`;
  }
  /* The menu as it stands after a choice: its lines say what is chosen now. */
  function said(id) {
    const s = kept(id), first = placeOf(id)?.querySelector('[data-menu-part=""]');
    if (first) first.innerHTML = html`${lines(id, parts(id, s))}`;
  }
  /* The field that looks among the rows of a list, on the line of its controls. Its id is what a repaint finds it by, so that typing
   * goes on where it was. */
  const field = (id, word, words) => html`<label class="search-field table-look">${icon('search')}<span class="sr-only">${word}</span><input class="search-input" id="look-${id}" type="search" data-table-look="${id}" value="${words}" placeholder="${word}" autocomplete="off"></label>`;
  function controls(id, s) {
    const {rows, lead = '', note = '', short, plain, find: looks} = s.spec;
    if (short || plain) return plain && lead ? html`<div class="table-controls">${lead}</div>` : '';
    if (!lead && rows && !rows.length) return '';
    return s.ticked.size ? chosen(id, s) : html`<div class="table-controls">${lead}${looks ? field(id, looks.word || say('look'), s.words) : ''}${display(id, s)}${note ? html`<p class="table-said">${note}</p>` : ''}</div>`;
  }
  function render(id, spec) {
    const s = kept(id);
    if (!s.spec && spec.order) [s.order, s.up = false] = spec.order;
    if (!s.spec && !readPreference('table.' + id)) for (const x of spec.columns) if (x.off) s.shut.add(x.key);
    s.spec = spec;
    if (spec.rows) { const held = new Set(spec.rows.map(spec.key)); for (const set of [s.ticked, s.hidden]) for (const key of [...set]) if (!held.has(key)) set.delete(key); }
    return html`<section class="table" data-table="${id}" aria-label="${spec.label}">${controls(id, s)}<div class="table-body">${body(id, s)}</div></section>`;
  }
  /* A figure is never cut, nor is what was done with a holding, nor the word over it: a column that is too narrow for either takes the widest one's width. The
   * others are measured again then, since the room between the columns has changed, and where all of them are more than the table has, the
   * name gives it. In a narrow table a name without room for its words on two lines, or for what came of it beside it, has a line of its own,
   * and the rest of its row stands under it; its last figure ends the name's line where the rest is still too wide. */
  const NARROW = 450, LINES = 2, DAY = /^[\d\s\u2013-]+$/; // a day is never broken, and neither are two with a dash between
  const crowded = (table) => table.offsetWidth > table.parentElement.clientWidth + 1 || Boolean(table.querySelector('col.is-said')) || [...table.querySelectorAll('td > .table-name .table-cell, td > .table-name .table-coded > span, td.is-state > .table-cell, td.is-state :is(.kind, .state-mark) > span')].some((cell) => cell.offsetParent && (cell.scrollWidth > cell.clientWidth + 1 || cell.offsetHeight > (DAY.test(cell.textContent.trim()) ? 1 : LINES) * parseFloat(getComputedStyle(cell).lineHeight) + 1));
  function stack(table) {
    const beside = [...table.rows[0]?.cells || []].filter((cell, i) => i && cell.offsetWidth), own = beside.filter((cell) => !cell.matches('.is-said')).length;
    if (!beside.length || table.parentElement.clientWidth >= NARROW || !crowded(table)) return;
    const tracks = (count) => table.style.setProperty('--table-tracks', count > 1 ? `repeat(${count}, minmax(min-content, max-content))` : 'minmax(0, 1fr)');
    tracks(own);
    table.classList.add('is-stacked');
    if (own < 3 || table.scrollWidth <= table.clientWidth + 1) return;
    tracks(own - 1);
    table.classList.add('is-paired');
  }
  /* How much wider a cell's words are than the cell: a figure cut by a part of a pixel ends in an ellipsis as well. */
  const over = (cell) => { const words = document.createRange(); words.selectNodeContents(cell); return Math.ceil(words.getBoundingClientRect().width - cell.getBoundingClientRect().width - 0.05); };
  function fit() {
    for (const table of $$('table.is-sheet')) {
      table.classList.remove('is-stacked', 'is-paired');
      const cols = [...table.querySelectorAll('col')], figures = [...table.querySelectorAll('td:is(.is-number, .is-count, .is-figures, .is-bar) > .table-cell, td.is-move .kind > span')], words = [...table.querySelectorAll('th:is(.is-number, .is-count, .is-figures, .is-bar) > .table-order > span')];
      for (let turn = 0; turn < cols.length; turn++) {
        const held = new Map(), needs = (cell, more) => { if (more > 0) held.set(cell.cellIndex, Math.max(held.get(cell.cellIndex) || 0, cell.offsetWidth + more)); };
        for (const cell of figures) needs(cell.closest('td'), over(cell));
        for (const word of words) { const more = word.offsetWidth - word.parentElement.clientWidth; needs(word.closest('th'), more > 0 ? more + 1 : 0); }
        if (!held.size) break;
        for (const [i, wide] of held) cols[i].style.width = `${wide}px`;
        if (table.offsetWidth > table.parentElement.clientWidth) cols[0].style.width = 'auto';
      }
      stack(table);
    }
    hold();
  }
  /* What a name and what came of it say where their room is less and less: all their parts, then one fewer from the end, then the
   * first alone; somebody's own words (`free`) are cut after a whole sentence, else after a whole word, and a figure never is. Each is
   * asked whether it fits, and the last one given is what stands. */
  function* shorter(text, parts, free) {
    for (let n = parts; n > 0; n--) if (yield [n, text]) return;
    if (!free) return;
    const ends = (granularity) => [...new Intl.Segmenter(I18N.locale, {granularity}).segment(text)].filter((x) => granularity === 'sentence' || x.isWordLike).map((x) => x.index + x.segment.trimEnd().length);
    const words = ends('word'), cut = (at) => { const said = text.slice(0, at).replace(/[\s,;:\uff0c\uff1b\uff1a]+$/, ''); return [1, /[.!?\u3002\uff01\uff1f]$/.test(said) ? said : `${said}${I18N.zh ? '' : ' '}\u2026`]; };
    let low = 0, high = words.length - 1;
    while (low < high) { const mid = Math.ceil((low + high) / 2); if (yield cut(words[mid])) low = mid; else high = mid - 1; }
    yield cut(ends('sentence').filter((at) => at <= words[low]).at(-1) || words[low] || text.length);
  }
  /* In a table whose names and answers go on under themselves each has two lines at most, at any width and text
   * size. All are drawn, then all are measured, turn by turn. */
  const WHOLE = new WeakMap();
  function hold() {
    let jobs = $$('.is-sheet:has(col.is-said) :is(td.is-said > .table-cell:has(> [data-said]), .table-name .table-cell, td.is-name > .table-under:not(.is-narrow))').filter((cell) => cell.offsetParent).map((cell) => {
      const said = [...cell.querySelectorAll(':scope > [data-said]')], parts = said.length ? said : [cell];
      if (!WHOLE.has(parts[0])) WHOLE.set(parts[0], parts[0].textContent);
      return {cell, parts, tries: shorter(WHOLE.get(parts[0]), parts.length, parts[0].dataset.said !== 'part'), fits: undefined, most: LINES * parseFloat(getComputedStyle(cell).lineHeight) + 1};
    });
    while (jobs.length) {
      jobs = jobs.filter((job) => {
        const {value, done} = job.tries.next(job.fits);
        if (done) return false;
        const [n, words] = value;
        job.parts.forEach((part, i) => { part.hidden = i >= n; });
        if (job.parts[0].textContent !== words) job.parts[0].textContent = words;
        return true;
      });
      for (const job of jobs) job.fits = layoutRect(job.cell).height <= job.most;
    }
  }
  /* The rows alone, drawn again where they stand: a field being typed in and an open menu keep their place. */
  function paint(id) {
    const here = placeOf(id)?.querySelector(':scope > .table-body'), held = here?.contains(document.activeElement) ? {...document.activeElement.dataset} : null;
    if (!here) return;
    here.innerHTML = html`${body(id, tables.get(id))}`;
    fit();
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
    said(id);
    paint(id);
  }
  function column(value) {
    const [id, key] = split(value), s = kept(id);
    if (!s.shut.delete(key)) s.shut.add(key);
    savePreference('table.' + id, {shut: [...s.shut]});
    app.pressed?.setAttribute('aria-checked', String(!s.shut.has(key)));
    said(id);
    paint(id);
  }
  function part(menu, key = '') { for (const one of menu.querySelectorAll('[data-menu-part]')) one.hidden = one.dataset.menuPart !== key; }
  function openMenu(button) { const root = button.parentElement, menu = root.querySelector('.menu'); part(menu); toggleMenu(menu, button, {root}); }
  function openPart(value) { const menu = app.pressed?.closest('.menu'), [, key] = split(value); if (!menu) return; part(menu, key); menu.querySelector(`[data-menu-part="${key}"] .menu-row:not(.is-back)`)?.focus({preventScroll: true}); }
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
  function untick(id) { kept(id).ticked.clear(); patchMain(); }
  function eye(value) { const [id, key] = split(value), {hidden} = kept(id); if (!hidden.delete(key)) hidden.add(key); patchMain(); }
  const setOf = (name) => (id) => tables.get(id)?.[name] || new Set();
  return {render, field, comparison: (id) => compared(kept(id)), near, has, peek, at: (id) => kept(id).at, restart, paint, fit, shorter, ticked: setOf('ticked'), hidden: setOf('hidden'), sort, column, openMenu, openPart, look, turn, tick, untick, eye};
})();

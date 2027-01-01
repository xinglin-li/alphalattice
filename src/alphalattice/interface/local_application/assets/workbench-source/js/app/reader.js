/* A list and, beside it, the one of it that is read (NOTICE names its source). The list
 * takes a third of the page, or what the line between the two was dragged to; the reader's head stays while its text rolls. The first
 * is read until another is chosen, so nothing stands blank; the address names the one chosen (`card`), and the up and down keys go
 * through the list. On a narrow page the one that is pressed opens under its own row.
 *
 *   Reader.draw('risk', {label, rows, key: (x) => id, lead, empty,   its words for a reader, its rows, the controls above both, and
 *                                                                    the one line that stands where there is no row
 *     part, stands,                                                  the list's share of the page before it is dragged, or a third;
 *                                                                    and whether the first is open on a narrow page before any is pressed
 *     row: (x) => ({mark, name, aside, under, figure}),              a row: its mark and its name, and at its end how long ago; under it
 *                                                                    what it is about, and at that line's end its one figure
 *     read: (x) => ({name, note, state, tools, body}),               the one read: its head, and what stands in it
 *     fresh: (x) => id})                                             what is new of a row until it is read: a row not read yet has a dot */
const Reader = (() => {
  const say = (key, slots) => t('workbench.page.reader_' + key, slots), KEPT = 400; // how many rows read before are remembered
  let now = null;
  const kept = (id) => readPreference('reader.' + id) || {}, keep = (id, more) => savePreference('reader.' + id, {...kept(id), ...more});
  const asked = () => now.rows.find((x) => now.key(x) === Board.opened()), here = () => asked() || now.rows[0];
  const pane = () => document.querySelector('#main .reader-one'), beside = () => Boolean(pane()) && getComputedStyle(pane()).position === 'absolute';

  /* ---- what it draws ---- */
  const bars = (n) => Array.from({length: n}, () => html`<span class="ph"></span>`);
  const one = (key, {name, note = '', state = '', tools = '', body}) => html`<article class="reader-one" aria-label="${name}"><header class="reader-head"><div class="reader-title"><h2>${name}${note ? html` <small>${note}</small>` : ''}</h2>${tools ? html`<span class="page-tools">${tools}</span>` : ''}</div>${state ? html`<p class="reader-state">${state}</p>` : ''}</header><div class="reader-body" id="reading-${key}" tabindex="0">${body}</div></article>`;
  function draw(id, spec) {
    now = {id, page: app.page, ...spec, rows: spec.rows || []};
    const {label, lead = '', empty = '', foot = '', key, row, read, fresh} = spec, chosen = here(), {part = spec.part, read: seen = []} = kept(id), known = new Set(seen);
    const face = (x) => {
      const {mark = '', name, aside = '', under = '', figure = ''} = row(x), unread = fresh && x !== chosen && !known.has(fresh(x));
      return html`<span class="reader-mark">${mark}</span><b data-tip="@overflow">${name}</b><span class="reader-aside">${unread ? html`<i class="reader-new" role="img" aria-label="${say('unread')}"></i>` : ''}${aside}</span><span class="reader-under">${under}${figure ? html`<span class="reader-figure num">${figure}</span>` : ''}</span>`;
    };
    const item = (x) => html`<li${x === chosen ? html` class="is-read${asked() || spec.stands ? ' is-asked' : ''}"` : ''}>${btnAttrs(face(x), 'reader-open', key(x), spec.whole ? 'reader-row is-whole' : 'reader-row', x === chosen ? 'aria-current="true"' : '')}${x === chosen ? one(key(x), read(x)) : ''}</li>`;
    const waiting = html`${Array.from({length: 6}, () => html`<li aria-hidden="true"><span class="reader-row is-waiting">${bars(2)}</span></li>`)}<li><div class="reader-one" aria-busy="true" aria-label="${t('Reading')}"><div class="reader-head">${bars(2)}</div><div class="reader-body">${bars(4)}</div></div></li>`;
    const rule = html`<div class="reader-rule" role="separator" aria-orientation="vertical" tabindex="0" aria-label="${say('width')}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(part || 33)}"></div>`;
    if (chosen) queueMicrotask(note);
    const over = lead ? html`<div class="table-controls">${lead}</div>` : '';
    if (spec.rows && !chosen) return html`<section class="reading" aria-label="${label}">${over}<p class="page-none">${empty}</p></section>`;
    return html`<section class="reading" aria-label="${label}">${over}<div class="reader" data-reader="${id}"${part ? html` style="--reader-part:${part}%"` : ''}><ol class="reader-list" aria-label="${label}">${spec.rows ? spec.rows.map(item) : waiting}${foot ? html`<li class="reader-foot">${foot}</li>` : ''}</ol>${rule}</div></section>`;
  }
  /* What was read is remembered once it has stood on screen, and the texts it cuts show how to unfold them. */
  function note() {
    if (now?.page !== app.page || !pane()) return;
    Board.markCut(); DataTable.fit();
    const x = here(), own = x && now.fresh?.(x), {read = []} = kept(now.id);
    if (own && !read.includes(own) && (asked() || beside())) keep(now.id, {read: [...read, own].slice(-KEPT)});
  }

  /* ---- which one ---- */
  /* On a narrow page the row that is pressed keeps its place while the one above it closes, and a second press closes its own. */
  function open(key) {
    const row = () => document.querySelector(`#main .reader-row[data-value="${CSS.escape(key)}"]`), lane = document.querySelector('.lane'), top = () => row()?.getBoundingClientRect().top || 0, was = top();
    replaceHash({card: !beside() && Board.opened() === key ? '' : key, part: ''});
    patchMain();
    lane?.scrollBy({top: top() - was, behavior: 'instant'});
    row()?.scrollIntoView({block: 'nearest', behavior: 'instant'});
  }
  /* Up and down go through the list from a row of it or from the page; a line that has the focus is moved by the left and right. */
  function keys(e) {
    const on = document.activeElement, by = {ArrowDown: 1, ArrowUp: -1}[e.key], wider = {ArrowRight: 2, ArrowLeft: -2}[e.key];
    if (now?.page !== app.page || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !pane()) return false;
    if (wider && on?.matches?.('.reader-rule')) { width(on.parentElement, partOf(on.parentElement, on.getBoundingClientRect().left) + wider); settle(on.parentElement); return true; }
    if (!by || on && on !== document.body && !on.matches?.('.reader-row, #main')) return false;
    const next = now.rows[now.rows.indexOf(here()) + by];
    if (!next) return false;
    open(now.key(next));
    document.querySelector('#main .reader-row[aria-current]')?.focus({preventScroll: true});
    return true;
  }

  /* ---- the line between the two ---- */
  let held = null;
  const partOf = (box, x) => { const {left, width: all} = box.getBoundingClientRect(); return 100 * (x - left) / all; };
  function width(box, part) {
    const all = box.getBoundingClientRect().width, most = 100 * (1 - param('reading-one') / all), least = 100 * param('reading-list') / all;
    box.style.setProperty('--reader-part', `${Math.max(least, Math.min(most, part)).toFixed(1)}%`);
  }
  const settle = (box) => keep(box.dataset.reader, {part: Number.parseFloat(box.style.getPropertyValue('--reader-part'))});
  function grab(e) { const rule = e.button === 0 && e.target.closest?.('.reader-rule'); if (rule) { held = rule; rule.setPointerCapture?.(e.pointerId); } }
  function drag(e) { if (held?.isConnected) width(held.parentElement, partOf(held.parentElement, e.clientX)); }
  function drop() { if (held?.isConnected) settle(held.parentElement); held = null; }
  return {draw, open, keys, grab, drag, drop};
})();

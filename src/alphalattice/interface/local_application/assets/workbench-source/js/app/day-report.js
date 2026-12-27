/* A day's report in the Workbench (2026-12-23): the page an export of that day gives, whole, in a frame that takes
 * the lane's place on the sheet. No script runs in the frame and no other origin may hold it (`/report/day`). The page
 * is written in the reader's language and in the Workbench's own type and colours, so that a saved one stands alone;
 * from here it takes the faces, the appearance chosen and that it stands on a sheet already. */
const DayReport = (() => {
  const FIELDS = ['update_task_id', 'update_publication_hash', 'position_basis'];
  const S = {src: '', state: '', refused: null, day: ''};
  const say = (key) => t('workbench.report.' + key);
  /* The update the address names: null on every other page, and where the reader asked for the review's own parts
   * (`parts`). Asked at every paint, so it reads the address and nothing else. */
  function named() {
    const q = hashParams();
    if (app.page !== 'report' || q.get('parts')) return null;
    let asked = null;
    try { asked = JSON.parse(q.get('review_selector') || 'null'); } catch { return null; }
    return asked && FIELDS.every((key) => asked[key]) ? Object.fromEntries(FIELDS.map((key) => [key, asked[key]])) : null;
  }
  const on = () => Boolean(named());
  /* That update and the review read with it: the one the address names, else the newest its history records. */
  function subject() {
    const selector = named();
    return selector && {selector, publication: hashParams().get('review_publication') || Data.reviewOf(selector)};
  }
  /* The address of a day's report, or of another page that reads the same day and review. */
  const at = (selector, publication = '', page = 'report', extra = {}) => ({page, extra: {review_selector: JSON.stringify(selector), review_publication: publication, ...extra}});
  const query = ({selector, publication}) => ({...selector, ...(publication ? {review_publication_hash: publication} : {})});
  // a review the address leaves unnamed is known once the workspace's history is read
  const known = (v) => Boolean(hashParams().get('review_publication')) || Data.workspaceStatus === 'ready';
  const title = () => S.day ? html`${t('Report')} ${S.day}` : t('Report');

  /* ---- the frame ---- */
  const frame = () => $('#report')?.firstElementChild || null;
  const inside = () => frame()?.contentDocument || null;
  function load(host, src, waits) {
    Object.assign(S, {src, state: src || waits ? 'loading' : '', refused: null, day: ''});
    host.replaceChildren();
    if (!src) return;
    const view = document.createElement('iframe');
    view.title = t('Report');
    view.setAttribute('sandbox', 'allow-same-origin allow-popups allow-popups-to-escape-sandbox allow-modals');
    view.addEventListener('load', () => { if (frame() === view) settle(); });
    // a frame's address carries the session as a read does
    Data.behind(() => {
      if (S.src !== src || host.firstElementChild) return;
      try { view.src = Data.addressOf(src); } catch (error) { Object.assign(S, {state: 'refused', refused: error}); return; }
      host.append(view);
    });
  }
  const dayOf = (title) => /\d{4}-\d{2}-\d{2}/.exec(title || '')?.[0] || '';
  /* A page that did not come says so and is not asked for again by itself: composing it once is what a day costs. */
  async function settle() {
    const page = inside(), view = frame();
    if (page?.querySelector('main > header')) {
      Object.assign(S, {state: 'shown', day: dayOf(page.title)});
      faces(frame().contentWindow);
      dress();
      Data.hear(page, ['pointerdown', 'keydown', 'wheel', 'touchmove', 'scroll']); // no script moves this page, so its scroll is the reader's
    } else {
      const here = await Data.here();
      if (frame() !== view) return; // another day was asked for meanwhile
      if (!here) return again(); // it waits for its Host
      Object.assign(S, {state: 'refused', refused: Error('local_web.service_answer_unreadable')});
    }
    patchMain();
  }
  /* The faces the Workbench draws with, which a file that stands alone cannot carry. */
  function faces(view) {
    const drawn = view.document.fonts;
    for (const sheet of document.styleSheets) {
      const from = sheet.href || document.baseURI; // the frame reads a face's address as its own page's, so it is given whole
      for (const rule of sheet.cssRules) {
        if (!(rule instanceof CSSFontFaceRule)) continue;
        const said = (name) => rule.style.getPropertyValue(name);
        const src = said('src').replace(/url\("?([^")]+)"?\)/g, (_, file) => `url("${new URL(file, from)}")`);
        drawn.add(new view.FontFace(said('font-family').replace(/"/g, ''), src, {weight: said('font-weight'), display: said('font-display'), unicodeRange: said('unicode-range') || 'U+0-10FFFF'}));
      }
    }
  }
  /* The appearance chosen here, whatever the system's is, and that the page stands on the Workbench's sheet, at its
   * side padding of this width. */
  function dress() {
    const root = S.state === 'shown' && inside()?.documentElement;
    if (!root) return;
    Object.assign(root.dataset, {framed: 'true', theme: effectiveTheme()});
    root.style.setProperty('--sheet-pad', getComputedStyle(document.documentElement).getPropertyValue('--layout-pad'));
  }
  /* Before every paint: the frame follows the address, and takes the lane's place once its page is there. */
  function sync() {
    const host = $('#report'), lane = $('#lane');
    if (!host || !lane) return;
    const v = subject(), src = v && known(v) ? '/report/day?' + new URLSearchParams({...query(v), language: I18N.zh ? 'zh' : 'en'}) : '';
    if (src !== S.src || Boolean(v) !== Boolean(S.state)) load(host, src, Boolean(v));
    host.hidden = S.state !== 'shown';
    lane.hidden = !host.hidden;
  }

  /* ---- the page around it ---- */
  function page() {
    const v = subject(), shown = S.state === 'shown';
    const work = shown && LiveRecord.ofUpdate(v.selector.update_task_id); // the work it is the report of, whose other sides are a tab each
    const verbs = shown ? html`${btn(say('print'), 'day-report-print')}${btn(say('save'), 'day-report-export', 'page', 'button primary')}` : '';
    const tools = [
      {ic: 'review', action: 'day-report-review', word: say('review'), why: say('review_why')},
      {ic: 'list', action: 'day-report-parts', word: say('parts'), why: say('parts_why')},
      {ic: 'file', action: 'day-report-export', value: 'delivery', word: t('Export delivery JSON')},
      ...(v?.publication ? [{ic: 'file', action: 'day-report-export', value: 'json', word: t('Export review JSON')}, {ic: 'file', action: 'day-report-export', value: 'html', word: t('Export review HTML')}] : [])];
    const body = S.state === 'refused' ? notRead(say('unread'), S.refused, '', btn(t('Read again'), 'day-report-again', '', 'button compact')) : shown ? '' : skeleton('body');
    return html`${objectHead(title(), '', verbs, '', tools, {views: work ? LiveRecord.sides(work, '') : ''})}${body}`;
  }
  function again() { S.src = ''; S.state = ''; patchMain(); }
  const print = () => frame()?.contentWindow?.print();
  /* A file leaves as the day's export, proved from its bytes; its page is the one shown here, which stands beside the
   * export and never in its record. It is named by the day it holds, whichever day the reader has gone on to meanwhile. */
  async function exported(what) {
    const doc = await Data.postDocument('/api/research/delivery', query(subject())), {presentation, ...sealed} = doc.value, page = presentation?.html ?? sealed.html, day = dayOf(page.split(/<\/?title>/)[1]);
    if (what === 'page') return download(page, `AlphaLattice-report-${day}.html`, 'text/html');
    if (what === 'delivery') return download(presentation ? JSON.stringify(sealed) : doc.text, `AlphaLattice-delivery-${day}.json`);
    const review = doc.value.sections.evidence_cro.value;
    return what === 'html' ? download(review.html, 'AlphaLattice-review.html', 'text/html') : download(JSON.stringify(review), 'AlphaLattice-review.json');
  }
  function open(selector, publication = '') { const to = at(selector, publication); navigate(to.page, to.extra); }
  const elsewhere = (name, extra) => { const v = subject(), to = at(v.selector, v.publication, name, extra); navigate(to.page, to.extra); };
  return {on, at, subject, open, page, sync, dress, title, print, exported, again,
    review: () => elsewhere('evidence'), parts: () => elsewhere('report', {parts: '1'})};
})();

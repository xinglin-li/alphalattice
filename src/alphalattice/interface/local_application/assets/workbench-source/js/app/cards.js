/* The pieces the four places share: a first line, rows, a picture of two lines, and the card a press brings in place. One
 * card is open at a time and the address names it (`card`), so a link, a reload and the browser's way back keep it. A thing
 * that opens carries its key in `data-card`: pressed, it moves and grows from where it stood. */
const Cards = (() => {
  const MOVE = 320, EASE = 'cubic-bezier(.2,.76,.18,1)'; // ms: the pages' one movement
  const opened = () => hashParams().get('card') || '';
  const places = () => new Map($$('#main [data-card]').map((el) => [el.dataset.card, el.getBoundingClientRect()]));
  /* Pressed, a thing opens its card, and an open one closes. A card inside another is named after it (`watch:ACN`). */
  function press(key) { show(opened() === key ? up(key) : key); }
  const up = (key) => key.split(':').slice(0, -1).join(':');
  function show(key) {
    const was = places();
    (key && !opened() ? pushHash : replaceHash)({card: key});
    patchMain();
    markCut();
    move(was);
  }
  function move(was) {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    for (const el of $$('#main [data-card]')) {
      const from = was.get(el.dataset.card), to = el.getBoundingClientRect(), timing = {duration: MOVE, easing: EASE};
      if (!from || !to.width || !el.animate || from.left === to.left && from.top === to.top && from.height === to.height && from.width === to.width) continue;
      el.animate([{transform: `translate(${from.left - to.left}px,${from.top - to.top}px)`}, {transform: 'none'}], timing);
      if (!el.matches('.page-card') || from.height === to.height && from.width === to.width) continue;
      el.animate([{transform: `scale(${from.width / to.width},${from.height / to.height})`}, {transform: 'none'}], {...timing, pseudoElement: '::before'}); // the ground grows, the words never stretch
      for (const part of el.children) part.animate([{opacity: 0}, {opacity: 1}], timing);
    }
  }

  /* ---- a first line, a row and a press with its count ---- */
  const first = (title, rest = '') => html`<div class="page-said"><h2>${title}</h2>${rest}</div>`;
  /* a company with several share classes at issue names each */
  const name = (row) => { const codes = (row.tickers || [row.ticker]).join(', '); return html`<span class="page-name"><b>${row.name || codes}</b>${row.name && row.name !== codes ? html` <small>${codes}</small>` : ''}</span>`; };
  const pill = (key, word, n) => btnAttrs(html`${word}${n === null ? '' : html` <b class="num">${count(n)}</b>`}`, 'card', key, 'page-press', html`${opened() === key ? '' : html`data-card="${key}" `}aria-pressed="${opened().split(':')[0] === key}"`);

  /* ---- what stands behind a finding: the filing's own words ---- */
  const quote = (x) => html`<figure class="page-quote">${fold(x.text)}<figcaption>${x.address ? html`<a href="${x.address}" target="_blank" rel="noopener noreferrer">${x.form} · ${x.filed}${icon('arrow')}</a>` : html`${x.form} · ${x.filed}`}</figcaption></figure>`;
  const fold = (text) => html`<div class="verdict-quote"><blockquote>${text}</blockquote>${btnAttrs(html`<span class="when-cut">${t('workbench.page.review_unfold')}</span><span class="when-whole">${t('workbench.page.review_fold')}</span>${icon('chevron')}`, 'quote-unfold', '', 'text-btn compact', 'aria-expanded="false"')}</div>`;
  // only a passage its place cuts is unfolded
  function markCut() { for (const text of $$('.verdict-quote > blockquote')) text.parentElement.toggleAttribute('data-cut', text.scrollHeight > text.clientHeight + 1); }
  function unfold(button) { button.setAttribute('aria-expanded', String(button.parentElement.classList.toggle('is-whole'))); }

  /* ---- the picture: two lines over the same days, and the day under the pointer ---- */
  const WIDE = 1000, HIGH = 280, plots = new Map(), drawn = new Set();
  const percent = (part) => signed(100 * part, 'ratio').replace(/%?$/, '%');
  function scaleOf(...lines) {
    const all = [0, ...lines.flat()], low = Math.min(...all), high = Math.max(...all), room = (high - low || 1) * 0.1;
    return (value) => (high + room - value) / (high - low + 2 * room);
  }
  const road = (values, y) => values.map((value, i) => `${i ? 'L' : 'M'}${(WIDE * i / (values.length - 1 || 1)).toFixed(1)} ${(HIGH * y(value)).toFixed(1)}`).join('');
  /* Both lines with no words: a card's small picture. */
  function lines(line) {
    const y = scaleOf(line.map((x) => x.ours), line.map((x) => x.index)), mine = road(line.map((x) => x.ours), y);
    return html`<svg viewBox="0 0 ${WIDE} ${HIGH}" preserveAspectRatio="none" aria-hidden="true"><path class="plot-zero" d="M0 ${(HIGH * y(0)).toFixed(1)}H${WIDE}"/><path class="plot-fill" d="${mine}L${WIDE} ${HIGH}L0 ${HIGH}Z"/><path class="plot-index" d="${road(line.map((x) => x.index), y)}"/><path class="plot-ours" d="${mine}"/></svg>`;
  }
  /* Two places on the picture's height, moved apart where their words would meet. */
  const APART = 0.12;
  function apart(a, b) {
    const near = Math.max(0, APART - Math.abs(a - b)) / 2, up = a <= b ? -near : near;
    return [a + up, b - up];
  }
  /* A date under a picture: the day, and over a longer line the year and month. */
  const long = (line) => Date.parse(line.at(-1).date) - Date.parse(line[0].date) > 300 * 864e5;
  /* The whole picture: `line` holds `{date, ours, index}`, `names` the two lines' own names, `spans` what else it can
   * cover; it is drawn once. Our line is what the page or the card is of, so the index alone is named beside it, and
   * neither where the words above already name both (`key`). `total` is what both came to, said where their lines end. */
  function picture(id, {line, names, label, spans = '', key = true, total = []}) {
    const y = scaleOf(line.map((x) => x.ours), line.map((x) => x.index)), once = drawn.has(id) ? '' : ' is-drawn', ticks = [0, 0.25, 0.5, 0.75, 1].map((part) => Math.round(part * (line.length - 1))).filter((i, n, all) => all.indexOf(i) === n);
    plots.set(id, {line, names});
    drawn.add(id);
    return html`<figure class="page-picture${once}">${key ? html`<figcaption><span class="is-index">${names[1]}</span>${spans}</figcaption>` : ''}
      <div class="page-plot${total.length ? ' has-total' : ''}" tabindex="0" role="img" data-plot="${id}" aria-label="${label}">${lines(line)}<i class="plot-end" style="top:${(100 * y(line.at(-1).ours)).toFixed(2)}%"></i>${apart(y(line.at(-1).ours), y(line.at(-1).index)).map((at, i) => total[i] ? html`<span class="plot-total num" style="top:${(100 * at).toFixed(2)}%">${total[i]}</span>` : '')}<output class="plot-read num" hidden></output></div>
      <div class="page-axis num" aria-hidden="true">${ticks.map((i) => html`<span style="left:${(100 * i / (line.length - 1 || 1)).toFixed(2)}%">${long(line) ? line[i].date.slice(0, 7) : LiveToday.dayOnly(line[i].date)}</span>`)}</div></figure>`;
  }
  function point(plot, at) {
    const {line, names} = plots.get(plot.dataset.plot), read = plot.querySelector('.plot-read'), i = Math.max(0, Math.min(line.length - 1, at)), x = line[i], left = 100 * i / (line.length - 1 || 1);
    plot.dataset.at = i;
    plot.style.setProperty('--plot-at', left + '%');
    read.hidden = false;
    read.dataset.end = left > 60 ? 'right' : 'left';
    read.innerHTML = markupOf(html`<b>${long(line) ? x.date : LiveToday.dayOnly(x.date)}</b><span>${names[0]} ${percent(x.ours)}</span><span>${names[1]} ${percent(x.index)}</span>`);
  }
  const leave = (plot) => { plot.querySelector('.plot-read').hidden = true; delete plot.dataset.at; };
  function trace(e) {
    const plot = e.target.closest?.('[data-plot]'), open = $('#main [data-plot][data-at]');
    if (open && open !== plot) leave(open);
    if (!plot || !plots.has(plot.dataset.plot)) return;
    const box = plot.getBoundingClientRect();
    point(plot, Math.round((e.clientX - box.left) / box.width * (plots.get(plot.dataset.plot).line.length - 1)));
  }
  /* The arrow keys read the picture day by day while it holds the focus. */
  function keys(e) {
    const plot = e.target.closest?.('[data-plot]'), step = {ArrowRight: 1, ArrowLeft: -1}[e.key];
    if (!plot || !step || !plots.has(plot.dataset.plot)) return false;
    point(plot, plot.dataset.at === undefined ? plots.get(plot.dataset.plot).line.length - 1 : Number(plot.dataset.at) + step);
    return true;
  }
  return {opened, press, first, name, pill, quote, fold, markCut, unfold, lines, picture, trace, keys};
})();

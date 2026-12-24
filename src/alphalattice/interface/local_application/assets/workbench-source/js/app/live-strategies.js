/* Strategies (2026-12-24): one card a strategy, its line beside the S&P 500 and its figures under their own names, from
 * the Host's one value (`/api/workbench/strategies`). Pressed, a card grows where it stands. */
const LiveStrategies = (() => {
  const S = {key: '', value: null, error: null, again: 0, span: ''};
  const say = (key) => t('workbench.page.strategies_' + key);
  const shows = () => app.page === 'strategies';

  /* ---- the read: again when a Task ends, since a finished book or study is a card ---- */
  function read() {
    if (Data.workspaceStatus !== 'ready') return;
    const language = I18N.zh ? 'zh' : 'en', key = JSON.stringify([language, S.again, Data.tasks().filter((x) => x.lifecycle === 'SUCCEEDED').map((x) => x.task_id)]);
    if (S.key === key) return;
    const reading = S.reading = {};
    Object.assign(S, {key, error: null, value: S.language === language ? S.value : null, language});
    void Data.read('/api/workbench/strategies?' + new URLSearchParams({language})).then((v) => { if (S.reading === reading) S.value = v; })
      .catch((error) => { if (S.reading === reading) { if (error.name === 'AbortError') S.key = ''; else S.error = error; } })
      .finally(() => { if (S.reading === reading && shows()) patchMain(); });
  }

  /* ---- a card ---- */
  const top = (x) => html`<span class="page-card-head"><b>${x.name}</b><span class="page-state${x.forward ? ' is-on' : ''}">${x.standing}</span></span>`;
  const figures = (all) => html`<span class="page-figures">${all.map((f) => html`<span data-tip="${f.meaning}"><small>${f.name}</small><b class="num">${f.value}</b></span>`)}</span>`;
  const closed = (x) => html`<li>${btnAttrs(html`${top(x)}${x.spans.length ? html`<span class="page-plot is-small">${Cards.lines(x.spans.at(-1).line)}</span>` : ''}${figures(x.figures)}`, 'card', x.key, 'page-card is-strategy', html`data-card="${x.key}" aria-expanded="false"`)}</li>`;
  function open(x, names) {
    const shown = x.spans.find((span) => span.name === S.span) || x.spans.at(-1);
    const spans = x.spans.length > 1 ? html`<span class="ui-segments" role="group">${x.spans.map((span) => segBtn(span.name, 'strategy-span', span.name, span === shown))}</span>` : '';
    const holdings = link(t('workbench.page.today_press_holdings'), 'portfolio', 'page-press', {book: x.key, performance: x.forward ? 'forward' : '', session: '', date: '', forward_update: ''});
    return html`<li class="is-open"><section class="page-card is-strategy" data-card="${x.key}">${btnAttrs(top(x), 'card', x.key, 'page-card-close', 'aria-expanded="true"')}
      ${shown ? Cards.picture(`${x.key}:${shown.name}`, {line: shown.line, names, label: x.name, spans}) : ''}${figures(x.opened)}
      <p class="page-tags">${x.tags.map((tag) => html`<span>${tag}</span>`)}</p><p class="page-tags page-note">${x.basis.map((said) => html`<span>${said}</span>`)}</p><nav class="page-presses">${holdings}</nav></section></li>`;
  }

  function page() {
    read();
    const {value: v, error} = S, head = objectHead(t('workbench.nav.strategies'), '', '', '', [], {day: ''});
    const again = error ? notRead(say('not_read'), error, '', btn(t('Try again'), 'strategies-again')) : '';
    if (!v) return html`${head}${again || html`<div class="page-column is-reading" aria-busy="true"><p class="sr-only" role="status">${say('reading')}</p></div>`}`;
    if (!v.strategies.length) return html`${head}${again || emptyState(say('none'), '', 'page-empty')}`;
    return html`${head}<div class="page-column"><ul class="page-board">${v.strategies.map((x) => (x.key === Cards.opened() ? open(x, v.names) : closed(x)))}</ul>${again}</div>`;
  }
  return {shows, page, observe: () => { if (shows()) read(); }, again: () => { S.again++; patchMain(); }, span: (name) => { S.span = name; patchMain(); }};
})();

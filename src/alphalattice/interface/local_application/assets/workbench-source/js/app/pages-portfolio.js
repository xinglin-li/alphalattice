/* A saved book's own report (Performance's past replay): its metrics, its chart with an observation cursor and the
 * window it is read over. */
const Portfolio = (() => {
  /* ---- chart ---- */
  function chartToolbar() {
    return html`<div class="chart-toolbar"><div class="chart-heading"><h2>${app.chart === 'daily' ? t('Daily returns') : t('Performance')}</h2><span class="chart-legend"><span><i class="legend-line"></i>${t('Study')}</span><span><i class="legend-line benchmark"></i>${t('Benchmark')}</span></span></div><div class="chart-controls">${rangeSegments()}<div class="segmented ui-segments" aria-label="${t('Chart measure')}">${segBtn(t('Indexed'), 'chart', 'indexed', app.chart === 'indexed')}${segBtn(t('Daily returns'), 'chart', 'daily', app.chart === 'daily')}</div></div></div>`;
  }
  function rangeSegments() {
    const rows = Data.series(), presets = Inspect.presetsFor(rows);
    if (!presets.length) return '';
    const [a, b] = Inspect.window(rows.length);
    return html`<div class="segmented ui-segments chart-ranges" aria-label="${t('Chart range')}">${presets.map(([key, label]) => segBtn(t(label), 'chart-range', key, Inspect.presetActive(key, rows, a, b)))}</div>`;
  }
  function heroTexts(i = null) {
    const rows = Data.series(), [a, b] = Inspect.window(rows.length), daily = app.chart === 'daily';
    // the indexed figure is the change from the window's base (the row before it, else 100), as the readings under the navigator read it
    const base = (key) => (a > 0 ? Number(rows[a - 1]?.[key]) : 100);
    const change = (r, key, dailyKey) => (daily ? signed(r?.[dailyKey], 'percent') : signed(Number.isFinite(Number(r?.[key])) && base(key) > 0 ? (Number(r[key]) / base(key) - 1) * 100 : null, 'percent'));
    const study = (r) => change(r, 'value', 'daily'), bench = (r) => change(r, 'benchmark', 'benchmarkDaily');
    if (i === null) return {value: study(rows[b]), span: dateRange(rows[a]?.date, rows[b]?.date)};
    const r = rows[i];
    return {value: study(r), span: html`${r?.date || ''} · ${t('Benchmark')} ${bench(r)}`};
  }
  function heroShow(i = null) {
    const head = $('.performance-surface .chart-headline'); if (!head) return;
    const {value, span} = heroTexts(i);
    head.querySelector('strong').innerHTML = html`${value}`;
    head.querySelector('small').innerHTML = html`${span}`;
    head.classList.toggle('is-reading', i !== null);
  }
  const chartUnder = () => {
    const s = Data.series();
    return t(app.chart === 'daily' ? 'Daily return (%) · {from} — {to}' : 'Indexed series · base 100 · {from} — {to}', {from: s[0]?.date || '', to: s[s.length - 1]?.date || ''});
  };
  function chartBlock() {
    const {value, span} = heroTexts();
    return html`${chartHead(value, t('Study'), span)}${chart(app.chart)}`;
  }
  function setChart(v) {
    app.chart = v;
    const surface = $('.performance-surface');
    if (!surface) return render();
    const place = lanePlace();
    $('#performanceChart').innerHTML = chartBlock();
    $$('[data-action="chart"]').forEach((x) => x.setAttribute('aria-pressed', String(x.dataset.value === v)));
    const h = $('.chart-heading h2');
    if (h) h.textContent = v === 'daily' ? t('Daily returns') : t('Performance');
    const under = $('.performance-surface .chart-under>span');
    if (under) under.textContent = chartUnder();
    bindCharts();
    laneTo(place);
  }
  /* The chart redrawn for the window in place: the SVG, its readers, the navigator's window,
   * the readings and the preset that matches. No page repaint; the scroll stays. */
  function redrawChart() {
    const box = $('#performanceChart');
    if (!box) return;
    box.innerHTML = chartBlock();
    bindCharts();
    navigatorLayout();
  }
  function navigatorLayout() {
    const nav = $('[data-navigator]');
    if (!nav) return;
    const plot = $('#performanceChart [data-chart]');
    const drawn = plot && CHART_ROWS.get(plot.dataset.chartId || 'portfolio');
    // A pending view read keeps the prior chart mounted. Its navigator measures the rows
    // and window that chart drew, as fitCharts does, until the accepted surface replaces it.
    const rows = drawn?.rows, [a, b] = drawn?.window || [];
    if (!Array.isArray(rows) || !rows.length || !Number.isInteger(a) || !Number.isInteger(b)
      || a < 0 || b < a || b >= rows.length || !rows[a]?.date || !rows[b]?.date) return;
    const n = rows.length;
    // The rail spans exactly the plot area as drawn (the SVG keeps its aspect and centres its
    // drawing), measured from the DOM, so a handle sits under the date it names.
    const rail = nav.querySelector('[data-rail]');
    if (plot) {
      const p = plot.getBoundingClientRect(), d = nav.getBoundingClientRect();
      if (p.width > 0 && d.width > 0) {
        rail.style.marginLeft = Math.max(0, p.left - d.left).toFixed(1) + 'px';
        rail.style.marginRight = Math.max(0, d.right - p.right).toFixed(1) + 'px';
      }
    }
    const at = (i) => ((i / Math.max(1, n - 1)) * 100).toFixed(3) + '%';
    const win = nav.querySelector('[data-window]');
    win.style.left = at(a);
    win.style.width = (((b - a) / Math.max(1, n - 1)) * 100).toFixed(3) + '%';
    nav.querySelector('[data-shade-start]').style.width = at(a);
    nav.querySelector('[data-shade-end]').style.width = (((n - 1 - b) / Math.max(1, n - 1)) * 100).toFixed(3) + '%';
    for (const handle of nav.querySelectorAll('[data-handle]')) {
      const i = handle.dataset.handle === 'start' ? a : b;
      handle.setAttribute('aria-valuenow', String(i));
      handle.setAttribute('aria-valuetext', rows[i].date);
    }
    nav.querySelector('[data-window-start]').textContent = rows[a].date;
    nav.querySelector('[data-window-end]').textContent = rows[b].date;
    nav.querySelector('[data-readings]').innerHTML = Inspect.readingsMarkup(rows, a, b);
    for (const button of $$('.performance-surface [data-action="chart-range"]')) button.setAttribute('aria-pressed', String(Inspect.presetActive(button.dataset.value, rows, a, b)));
    Inspect.syncObservation();
  }
  /* The navigator's pointer and keyboard: drag a handle, pan the window, press outside it to
   * bring the nearer handle there, arrows on a focused handle. Every move sets the window. */
  function bindNavigator() {
    const nav = $('[data-navigator]');
    if (!nav || nav.dataset.bound) return;
    nav.dataset.bound = 'true';
    const rail = nav.querySelector('[data-rail]'), win = nav.querySelector('[data-window]');
    const count = () => Data.series().length;
    const indexAt = (clientX) => { const box = rail.getBoundingClientRect(); return Math.round(Math.max(0, Math.min(1, (clientX - box.left) / Math.max(1, box.width))) * (count() - 1)); };
    let drag = null;
    rail.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || !count()) return;
      const [a, b] = Inspect.window(count()), i = indexAt(e.clientX), handle = e.target.closest('[data-handle]');
      if (handle) drag = {mode: handle.dataset.handle, a, b};
      else if (e.target.closest('[data-window]')) drag = {mode: 'pan', a, b, from: i};
      else { const mode = Math.abs(i - a) <= Math.abs(i - b) ? 'start' : 'end'; drag = {mode, a, b}; Inspect.setWindow(mode === 'start' ? i : a, mode === 'end' ? i : b); }
      rail.setPointerCapture(e.pointerId);
      win.classList.add('is-dragging');
      e.preventDefault();
    });
    rail.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const i = indexAt(e.clientX), n = count();
      if (drag.mode === 'start') Inspect.setWindow(Math.min(i, drag.b - 1), drag.b);
      else if (drag.mode === 'end') Inspect.setWindow(drag.a, Math.max(i, drag.a + 1));
      else { const span = drag.b - drag.a, a = Math.max(0, Math.min(n - 1 - span, drag.a + (i - drag.from))); Inspect.setWindow(a, a + span); }
    });
    const release = () => { drag = null; win.classList.remove('is-dragging'); };
    rail.addEventListener('pointerup', release);
    rail.addEventListener('pointercancel', release);
    rail.addEventListener('dblclick', () => Inspect.setWindow(0, count() - 1));
    for (const handle of nav.querySelectorAll('[data-handle]')) {
      handle.addEventListener('keydown', (e) => {
        const n = count(), [a, b] = Inspect.window(n), start = handle.dataset.handle === 'start';
        const step = e.shiftKey ? 21 : 1, page = 63;
        const moves = {ArrowLeft: -step, ArrowRight: step, ArrowDown: -step, ArrowUp: step, PageDown: -page, PageUp: page};
        let next = null;
        if (e.key in moves) next = (start ? a : b) + moves[e.key];
        else if (e.key === 'Home') next = start ? 0 : a + 1;
        else if (e.key === 'End') next = start ? b - 1 : n - 1;
        if (next === null) return;
        e.preventDefault();
        if (start) Inspect.setWindow(Math.min(next, b - 1), b); else Inspect.setWindow(a, Math.max(next, a + 1));
        handle.focus({preventScroll: true});
      });
    }
    if (!bindNavigator.resizing) { bindNavigator.resizing = true; let raf = 0; addEventListener('resize', () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(navigatorLayout); }, {passive: true}); }
    navigatorLayout();
  }
  /* Pointer, keyboard and click interaction on every chart; the cursor is a reading position. */
  function bindCharts() {
    fitCharts();
    if (!bindCharts.resizing) {
      bindCharts.resizing = true;
      let settle = 0;
      addEventListener('resize', () => { clearTimeout(settle); settle = setTimeout(() => { if (fitCharts()) bindCharts(); }, 150); }, {passive: true});
    }
    for (const target of $$('[data-chart]')) {
      const id = target.dataset.chartId || 'portfolio', spec = CHART_ROWS.get(id);
      if (!spec) continue;
      const {rows, lines, window: [a, b]} = spec, n = b - a + 1, own = id === 'portfolio', valueOf = spec.value || fmt;
      const wrap = target.closest('[data-chart-wrap]');
      const tip = wrap.querySelector('[data-tooltip]');
      const cross = wrap.querySelector('[data-cross]');
      let index = own ? Math.max(a, Math.min(b, Inspect.observation)) : b;
      const position = (i) => {
        const w = Number(target.dataset.width), l = Number(target.dataset.left), r = Number(target.dataset.right);
        return chartX(i - a, n, l, w - l - r, target.dataset.chart === 'daily');
      };
      const marker = wrap.querySelector('[data-marker]');
      const yOf = (z) => {
        const top = Number(target.dataset.top), bottom = Number(target.dataset.bottom), h = Number(target.dataset.height);
        const lo = Number(target.dataset.min), hi = Number(target.dataset.max);
        return top + ((hi - z) / Math.max(1e-9, hi - lo)) * (h - top - bottom);
      };
      const crossAt = (i) => {
        if (i < a || i > b) { cross.setAttribute('opacity', '0'); marker?.setAttribute('opacity', '0'); return; }
        const x = position(i);
        cross.setAttribute('x1', x);
        cross.setAttribute('x2', x);
        cross.setAttribute('opacity', '1');
        // the marker rides the study line (the first drawn series) at the read observation
        const line = lines.find((l) => l.cls !== 'benchmark'), z = line ? rows[i]?.[target.dataset.chart === 'daily' ? line.daily : line.key] : null;
        if (marker && z !== null && z !== undefined && Number.isFinite(z) && target.dataset.chart !== 'daily') {
          marker.setAttribute('cx', x);
          marker.setAttribute('cy', yOf(z));
          marker.setAttribute('opacity', '1');
        } else marker?.setAttribute('opacity', '0');
      };
      const pointerIndex = (e) => {
        const box = target.getBoundingClientRect();
        const share = (e.clientX - box.left) / Math.max(1, box.width);
        return a + Math.max(0, Math.min(n - 1, target.dataset.chart === 'daily' ? Math.floor(share * n) : Math.round(share * (n - 1))));
      };
      const rest = () => {
        tip.hidden = true;
        if (own) { crossAt(Inspect.observation); heroShow(null); }
        else cross.setAttribute('opacity', '0');
      };
      const show = (i) => {
        index = i;
        const r = rows[i];
        crossAt(i);
        if (own) { heroShow(i); return; }
        const daily = target.dataset.chart === 'daily';
        tip.innerHTML = html`<span class="tip-date">${r.date}</span>${lines.map((line) => html`<span class="tip-row"><i class="tip-key ${line.cls}"></i><strong>${daily ? num(r[line.daily], 'percent') : valueOf(r[line.key])}</strong><span>${t(line.label)}</span></span>`)}<span class="muted">${spec.note || t(own ? 'Published returns · click to hold observation' : 'The owner\'s rows, indexed for reading')}</span>`;
        tip.hidden = false;
        const rect = target.closest('svg').getBoundingClientRect();
        const x = (position(i) / Number(target.dataset.width)) * rect.width;
        tip.style.left = Math.max(param('space-2'), Math.min(wrap.clientWidth - tip.offsetWidth - param('space-2'), x + param('chart-tick-gap'))) + 'px';
        tip.style.top = param('space-1') + 'px';
      };
      if (own) crossAt(index);
      target.addEventListener('pointermove', (e) => show(pointerIndex(e)));
      target.addEventListener('pointerleave', rest);
      target.addEventListener('click', (e) => {
        if (!own) return;
        Inspect.selectObservation(pointerIndex(e));
        show(Inspect.observation);
      });
      target.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && own) { e.preventDefault(); rest(); return; } // lets go: the hero returns to the window
        if (['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(e.key)) {
          e.preventDefault();
          const next = e.key === 'Home' ? a : e.key === 'End' ? b : index + (e.key === 'ArrowRight' ? 1 : -1);
          index = Math.max(a, Math.min(b, next));
          if (own) Inspect.selectObservation(index);
          show(index);
        }
        if (e.key === 'Enter') {
          e.preventDefault();
          if (own) Inspect.openLens('observation');
          else LiveViews.chartData();
        }
      });
      target.addEventListener('focus', () => show(own ? Inspect.observation : index));
      target.addEventListener('blur', rest);
    }
    if ($('#performanceChart')) Inspect.syncObservation();
    bindNavigator();
  }

  /* ---- pages ---- */
  const METRIC_STATS = [
    ['annual', 'Annualized return', (m) => num(m.annual, 'percent'), 'annualized'],
    ['vol', 'Volatility', (m) => num(m.vol, 'percent'), 'annualized'],
    ['drawdown', 'Maximum drawdown', (m) => num(m.drawdown, 'percent'), 'peak to trough'],
    ['sharpe', 'Sharpe', (m) => fmt(m.sharpe), 'ratio'],
    ['sortino', 'Sortino', (m) => fmt(m.sortino), 'ratio · downside variation'],
  ];
  /* A whole-report value of the saved book: the owner's number over the report interval, net of
   * the declared cost; never recomputed here, and never the shown session's own figure. */
  // The basis every tile shares is said once under the strip; each tile keeps only its own word.
  const reportNote = () => {
    const s = Data.subject(), rows = Data.series();
    return t('whole report {from} — {to} · net of {c} bps per side · the owner\'s values, not recomputed here', {from: rows[0]?.date || s?.support?.start || '', to: rows[rows.length - 1]?.date || s?.support?.end || '', c: count(s?.cost_per_side)});
  };
  // the strip's line: the facts (span, cost); the sentence about whose values they are is the (i)
  const reportSpan = () => {
    const s = Data.subject(), rows = Data.series();
    return t('Whole report {from} — {to} · net of {c} bps per side', {from: rows[0]?.date || s?.support?.start || '', to: rows[rows.length - 1]?.date || s?.support?.end || '', c: count(s?.cost_per_side)});
  };
  function metricStat([key, label, value, word]) {
    const m = Data.metrics(), absent = !Number.isFinite(m[key]) && LiveViews.metricAbsence(key);
    const inspect = html`<button class="metric-open" data-action="proof-open" data-value="${key}" aria-label="${t('Inspect ' + key + ' source and limitations')}"><span>${absent ? t('Not recorded') : value(m)}</span>${icon('arrow')}</button>`;
    return stat(t(label), inspect, absent ? `${t('Not recorded in the saved report')} · ${absent.detail ? t(absent.detail) : ''}` : t(Number.isFinite(m[key]) ? word : 'Not supplied by this saved report'), Boolean(absent));
  }
  /* The saved book's whole report as it was published: the owner's metrics, then its chart. */
  function report() {
    const cameTo = LiveViews.underAYear('annual') ? stat(t('workbench.page.holdings_total'), num(Data.metrics().total, 'percent'), t('workbench.page.holdings_no_yearly')) : '';
    const metrics = html`<div class="stat-strip rail five">${cameTo}${METRIC_STATS.filter(([key]) => !LiveViews.underAYear(key)).map(metricStat)}</div>`;
    const basis = html`<div class="caption metric-basis">${icon('lock')}<span>${hint(reportSpan(), reportNote())}</span></div>`;
    return html`<section class="performance-surface" aria-label="${t('Historical portfolio performance')}" data-box="figure"><div>${metrics}${basis}</div>${chartToolbar()}<div id="performanceChart">${chartBlock()}</div>${Inspect.observationDock()}<div class="chart-under"><span>${chartUnder()}</span>${btn(t('Underlying values'), 'chart-data', '', 'text-btn')}</div><p class="caption">${Data.notice()}</p></section>`;
  }
  return {report, setChart, redrawChart, bindCharts};
})();
PAGES.portfolio = () => LiveHoldings.page();
PAGES.performance = () => LiveHoldings.performance();
PAGES.compare = () => LiveHoldings.compare();

Object.assign(ACTIONS, {
  'portfolio-tab': () => LiveHoldings.showChecks(),
  'portfolio-performance': (v) => LiveHoldings.showReplay(v),
  'holdings-day': (value) => LiveHoldings.choose(value),
  chart: (v) => Portfolio.setChart(v),
  'chart-range': (key) => { const [a, b] = Inspect.presetWindow(key); Inspect.setWindow(a, b); },
  'chart-data': (which) => LiveViews.chartData(which),
});
Object.assign(ON_CHANGE, {
  holdingsSession: (e) => LiveHoldings.choose(e.target.value),
  compareSelect: (e) => Data.compare(e.target.value),
});

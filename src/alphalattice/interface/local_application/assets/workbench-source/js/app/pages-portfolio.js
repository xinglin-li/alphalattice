/* The holdings' pages, and the reading of a chart that stands on one of the older pages: two saved books side by side. */
const Portfolio = (() => {
  /* Pointer and keyboard on every such chart. */
  function bindCharts() {
    fitCharts();
    if (!bindCharts.resizing) {
      bindCharts.resizing = true;
      let settle = 0;
      addEventListener('resize', () => { clearTimeout(settle); settle = setTimeout(() => { if (fitCharts()) bindCharts(); }, 150); }, {passive: true});
    }
    for (const target of $$('[data-chart]')) {
      const spec = CHART_ROWS.get(target.dataset.chartId);
      if (!spec) continue;
      const {rows, lines, window: [a, b]} = spec, n = b - a + 1, valueOf = spec.value || fmt;
      const wrap = target.closest('[data-chart-wrap]');
      const tip = wrap.querySelector('[data-tooltip]');
      const cross = wrap.querySelector('[data-cross]');
      let index = b;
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
        cross.setAttribute('opacity', '0');
      };
      const show = (i) => {
        index = i;
        const r = rows[i];
        crossAt(i);
        const daily = target.dataset.chart === 'daily';
        tip.innerHTML = html`<span class="tip-date">${r.date}</span>${lines.map((line) => html`<span class="tip-row"><i class="tip-key ${line.cls}"></i><strong>${daily ? num(r[line.daily], 'percent') : valueOf(r[line.key])}</strong><span>${t(line.label)}</span></span>`)}<span class="muted">${spec.note || t('The owner\'s rows, indexed for reading')}</span>`;
        tip.hidden = false;
        const rect = target.closest('svg').getBoundingClientRect();
        const x = (position(i) / Number(target.dataset.width)) * rect.width;
        tip.style.left = Math.max(param('space-2'), Math.min(wrap.clientWidth - tip.offsetWidth - param('space-2'), x + param('chart-tick-gap'))) + 'px';
        tip.style.top = param('space-1') + 'px';
      };
      target.addEventListener('pointermove', (e) => show(pointerIndex(e)));
      target.addEventListener('pointerleave', rest);
      target.addEventListener('keydown', (e) => {
        if (['ArrowRight', 'ArrowLeft', 'Home', 'End'].includes(e.key)) {
          e.preventDefault();
          const next = e.key === 'Home' ? a : e.key === 'End' ? b : index + (e.key === 'ArrowRight' ? 1 : -1);
          index = Math.max(a, Math.min(b, next));
          show(index);
        }
      });
      target.addEventListener('focus', () => show(index));
      target.addEventListener('blur', rest);
    }
  }
  return {bindCharts};
})();
PAGES.portfolio = () => LiveHoldings.page();
PAGES.compare = () => LiveHoldings.compare();

Object.assign(ACTIONS, {
  'holdings-day': (value) => LiveHoldings.choose(value),
});
Object.assign(ON_CHANGE, {
  holdingsSession: (e) => LiveHoldings.choose(e.target.value),
  compareSelect: (e) => Data.compare(e.target.value),
});

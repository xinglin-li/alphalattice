/* Which factors still tell the returns that follow: one finished study at a time (`/api/workbench/factors`). A picture of every
 * factor's t value, a row a family, with the mark the correction for all of them asks for: what holds stands past it. Then the
 * table of them, and each factor opened in the panel: what it measures, where it comes from and what is known against it, then
 * its results. The study's own page keeps its address (`study`). */
const LiveFactors = (() => {
  const S = {kind: 'all'}, say = (key, slots) => t('workbench.page.factor_' + key, slots), tried = (key, slots) => t('workbench.page.tries_' + key, slots), {share} = Researches;
  const shows = () => app.page === 'factor' && !hashParams().get('study');

  /* ---- a factor in words ---- */
  /* The family of each factor the product computes, and the paper it comes from or the person it is named after. */
  const KNOWN = {
    amihud_21: ['liquidity', 'amihud'], amihud_252: ['liquidity', 'amihud'], beta_252: ['systematic', 'sharpe'], beta_63: ['systematic', 'sharpe'], bollinger_pctb_20_2: ['technical', 'John Bollinger'], cmf_21: ['technical', 'Marc Chaikin'],
    corwin_schultz_spread_21: ['liquidity', 'corwin'], coskew_252: ['moments', 'harvey'], cutler_rsi_14: ['technical', 'J. Welles Wilder'], directional_strength_14: ['technical', 'J. Welles Wilder'], dist_52w_high: ['trend', 'george'], dist_52w_low: ['trend'],
    dollar_volume_21: ['liquidity'], dollar_volume_252: ['liquidity'], downside_beta_252: ['systematic', 'downside'], downside_vol_63: ['volatility', 'ang'], drawdown_252: ['trend'], garman_klass_vol_21: ['volatility', 'garman'], idio_skew_252: ['moments', 'harvey'],
    idio_vol_252: ['volatility', 'ang'], information_discreteness_252: ['momentum', 'da'], kurt_63: ['moments'], ma_gap_50_200: ['trend', 'lo'], market_corr_252: ['systematic'], market_corr_63: ['systematic'], max_21: ['lottery', 'bali'], min_21: ['lottery', 'bali'],
    mom_126_21: ['momentum', 'jegadeesh93'], mom_252_21: ['momentum', 'jegadeesh93'], momentum_consistency_252: ['momentum', 'grinblatt'], obv_slope_63: ['technical', 'Joseph Granville'], parkinson_vol_21: ['volatility', 'parkinson'], price_to_ma_200: ['trend', 'lo'],
    price_volume_corr_63: ['volume', 'karpoff'], residual_mom_252_21: ['momentum', 'blitz'], return_autocorr_21: ['volume', 'jegadeesh90'], rev_21: ['reversal', 'jegadeesh90'], rev_5: ['reversal', 'jegadeesh90'], rev_63: ['reversal', 'jegadeesh90'], rogers_satchell_vol_21: ['volatility', 'rogers'],
    seasonality_12m: ['seasonality', 'heston'], skew_252: ['moments'], skew_63: ['moments'], stoch_k_14: ['technical', 'George Lane'], top5_return_mean_21: ['lottery', 'bali'], trend_r2_252: ['trend'], vol_21: ['volatility', 'ang'], vol_252: ['volatility', 'ang'], vol_63: ['volatility', 'ang'],
    volume_trend_slope_63: ['volume', 'blume'], volume_vol_63: ['volume', 'blume'], volume_zscore_21: ['volume', 'blume'], yang_zhang_vol_21: ['volatility', 'yang'],
  };
  /* What is known against a family, by the paper that found it. */
  const AGAINST = {momentum: 'daniel', reversal: 'avramov', volatility: 'cakici', systematic: 'frazzini', moments: 'boyer', technical: 'sullivan', lottery: 'hou', trend: 'george', liquidity: 'amihud', seasonality: 'heston', volume: ''};
  /* Each paper by its authors and year, and its DOI; where a DOI is opened, the Host says. */
  const PAPERS = {
    amihud: ['Amihud 2002', '10.1016/S1386-4181(01)00024-6'], sharpe: ['Sharpe 1964', '10.1111/j.1540-6261.1964.tb02865.x'], corwin: ['Corwin, Schultz 2012', '10.1111/j.1540-6261.2012.01729.x'], harvey: ['Harvey, Siddique 2000', '10.1111/0022-1082.00247'],
    george: ['George, Hwang 2004', '10.1111/j.1540-6261.2004.00695.x'], downside: ['Ang, Chen, Xing 2006', '10.1093/rfs/hhj035'], ang: ['Ang, Hodrick, Xing, Zhang 2006', '10.1111/j.1540-6261.2006.00836.x'], garman: ['Garman, Klass 1980', '10.1086/296072'],
    parkinson: ['Parkinson 1980', '10.1086/296071'], rogers: ['Rogers, Satchell 1991', '10.1214/aoap/1177005835'], yang: ['Yang, Zhang 2000', '10.1086/209650'], jegadeesh93: ['Jegadeesh, Titman 1993', '10.1111/j.1540-6261.1993.tb04702.x'],
    grinblatt: ['Grinblatt, Moskowitz 2004', '10.1016/S0304-405X(03)00176-4'], blitz: ['Blitz, Huij, Martens 2011', '10.1016/j.jempfin.2011.01.003'], da: ['Da, Gurun, Warachka 2014', '10.1093/rfs/hhu003'], jegadeesh90: ['Jegadeesh 1990', '10.1111/j.1540-6261.1990.tb05110.x'],
    bali: ['Bali, Cakici, Whitelaw 2011', '10.1016/j.jfineco.2010.08.014'], lo: ['Lo, Mamaysky, Wang 2000', '10.1111/0022-1082.00265'], heston: ['Heston, Sadka 2008', '10.1016/j.jfineco.2007.02.003'], blume: ['Blume, Easley, O\u2019Hara 1994', '10.1111/j.1540-6261.1994.tb04424.x'], karpoff: ['Karpoff 1987', '10.2307/2330874'],
    daniel: ['Daniel, Moskowitz 2016', '10.1016/j.jfineco.2015.12.002'], avramov: ['Avramov, Chordia, Goyal 2006', '10.1111/j.1540-6261.2006.01060.x'], cakici: ['Bali, Cakici 2008', '10.1017/S002210900000274X'], frazzini: ['Frazzini, Pedersen 2014', '10.1016/j.jfineco.2013.10.005'],
    boyer: ['Boyer, Mitton, Vorkink 2010', '10.1093/rfs/hhp041'], sullivan: ['Sullivan, Timmermann, White 1999', '10.1111/0022-1082.00163'], hou: ['Hou, Loh 2016', '10.1016/j.jfineco.2016.02.013'], mclean: ['McLean, Pontiff 2016', '10.1111/jofi.12365'],
  };
  const known = (x) => KNOWN[x.factor] || [], nameOf = (x) => KNOWN[x.factor] ? say('name_' + x.factor) : x.factor.replaceAll('_', ' '), // the workspace's own by the name it was given
    familyOf = (x) => known(x)[0] ? say('family_' + known(x)[0]) : '';
  const paper = (key) => PAPERS[key] ? html`<a class="factor-paper" href="${S.papersAt}${PAPERS[key][1]}" target="_blank" rel="noopener noreferrer">${PAPERS[key][0]}${icon('arrow')}</a>` : key;
  const inkOf = (one) => one.state === 'passed' ? 'var(--line-ink)' : 'var(--rest-ink)', wordOf = (x) => t('workbench.page.judged_' + x.state), stateOf = (x) => Board.state(x.state, wordOf(x));
  const number = (value, places) => value == null ? '' : fmt(value, places), rise = (part) => part == null ? '' : html`<span class="${Board.toneOf(share(part))}">${share(part)}</span>`;
  const titleOf = (study) => study.title || say('untitled', {day: dayOf(study.ended_at)});
  const scored = (one, x) => tried('scored', {t: number(one.t, 2), mark: number(x.needed, 2)}), each = (x) => say('each', {n: count(x.horizon)});

  /* ---- the study in figures ---- */
  function figures(study, x) {
    const best = x.factors.find((one) => one.t != null);
    return Board.strip([
      {name: say('tested'), value: count(study.factors), note: x.tested > x.factors.length ? say('together', {n: count(x.tested)}) : ''},
      {name: t('workbench.page.judged_passed'), value: count(x.passed)},
      best && {name: say('best'), value: btnAttrs(nameOf(best), 'card', best.factor, 'table-open'), note: scored(best, x), tip: say('t_tip', {n: count(x.tested)})},
      best && {name: say('ic'), value: number(best.ic, 3), note: Researches.span(x, Researches.years), tip: say('ic_tip')},
      best && {name: say('spread'), value: share(best.spread), tone: Board.toneOf(share(best.spread)), note: each(x), tip: say('spread_tip')},
    ], titleOf(study));
  }

  /* ---- the picture ---- */
  /* The factors by family, the family of the strongest one first, each with its strongest first. */
  function families(placed) {
    const found = new Map();
    for (const one of placed) { const key = known(one)[0] || ''; found.set(key, [...(found.get(key) || []), one]); }
    return [...found].map(([key, all]) => ({name: key ? say('family_' + key) : say('family_own'), all}));
  }
  /* Every factor by its t value, a row a family. `first`: another page's picture, whose dots lead to the factor on this one. */
  function drawn(x, {shown = () => true, first = false} = {}) {
    const placed = x.factors.filter((one) => one.t != null);
    if (!placed.length) return '';
    const mark = {value: x.needed, name: tried('mark_now', {mark: number(x.needed, 2)}), tip: say('t_tip', {n: count(x.tested)})}, legend = [['passed', t('workbench.page.judged_passed')], ['failed', t('workbench.page.judged_failed')]];
    const lie = (one) => ({key: first ? `${x.study}:${one.factor}` : one.factor, name: nameOf(one), value: one.t, kind: one.state, faded: !shown(one), said: [[tried('ended'), wordOf(one)], [tried('t'), number(one.t, 2)], [tried('needed'), number(x.needed, 2)]]});
    return Chart.spread({label: say('picture'), groups: families(placed).map(({name, all}) => ({name, all: all.map(lie)})), mark, legend, act: first ? 'factors-open' : 'card', beside: first ? html`<span class="plot-beside">${say('picture')}</span>` : ''});
  }
  function picture(x, shown) {
    const own = drawn(x, {shown});
    return own && Board.card('t', {ic: 'bars', name: say('picture')}, own);
  }

  /* ---- the table ---- */
  const KINDS = {all: () => true, passed: (x) => x.state === 'passed', other: (x) => x.state !== 'passed'};
  /* `x` is the test of the study in view; without it the table holds its place while they are read. */
  function table(studies = [], study = null, x = null) {
    const rows = x?.factors, n = (kind) => rows?.filter(KINDS[kind]).length;
    const choice = studies.length > 1 ? picker('factorStudy', studies.map((one) => ({value: one.study, title: titleOf(one), meta: say('row', {n: count(one.factors), ahead: count(one.horizon)})})), {action: 'factor-study', selected: study.study, label: say('study')}) : '';
    const kinds = Board.choose(tried('ended'), 'factors-show', S.kind, [['all', tried('all'), n('all')], ['passed', t('workbench.page.judged_passed'), n('passed')], ['other', t('workbench.page.judged_failed'), n('other')]]);
    const columns = [
      {key: 'name', word: say('factor'), say: nameOf},
      {key: 'family', word: say('family'), least: 1, width: 'date', say: familyOf, by: familyOf},
      {key: 'state', word: tried('ended'), width: 'state', say: stateOf, by: (one) => one.state === 'passed' ? 1 : 0},
      {key: 't', word: tried('t'), width: 'number', sum: x ? tried('mark', {mark: number(x.needed, 2)}) : '', say: (one) => number(one.t, 2), by: (one) => one.t},
      {key: 'ic', word: say('ic'), width: 'number', say: (one) => number(one.ic, 3), by: (one) => one.ic},
      {key: 'recent', word: say('recent'), width: 'figures', sum: rows?.length ? say('since', {month: Researches.month(rows[0].spans.at(-1).from)}) : '', least: 1, say: (one) => number(one.spans.at(-1).ic, 3), by: (one) => one.spans.at(-1).ic},
      {key: 'spread', word: say('spread'), width: 'figures', sum: x ? each(x) : '', least: 1, say: (one) => rise(one.spread), by: (one) => one.spread},
      {key: 'better', word: say('better'), least: 2, width: 'date', say: (one) => say('better_' + one.better)},
    ];
    const looks = {word: say('look'), of: (one) => `${nameOf(one)} ${familyOf(one)}`};
    return DataTable.render('factors', {label: say('factor'), rows: rows && rows.filter(KINDS[S.kind]), key: (one) => one.factor, columns, order: ['t'], unit: say('unit'), lead: html`${choice}${kinds}`, find: looks, open: true, ink: inkOf, empty: html`<p class="page-none">${say('no_such')}</p>`});
  }

  /* ---- one factor, opened ---- */
  const held = (rows) => rows.filter(([, value]) => !isBlank(value));
  /* What it measures, where it comes from and what is known against it, each with its paper. */
  function about(one) {
    const [family, from] = known(one), cite = (word, by) => html`${word}${by ? html` ${paper(by)}` : ''}`;
    if (!family) return [];
    return [[say('measures'), say('says_' + one.factor)], ...(from ? [[say('source'), paper(from)]] : []), [say('known'), html`<span class="factor-known">${cite(say('known_' + family), AGAINST[family])}</span>${PAPERS[from] ? html`<span class="factor-known">${cite(say('known_after'), 'mclean')}</span>` : ''}`]];
  }
  function came(one, x) {
    return held([[tried('t'), html`${number(one.t, 2)} <small>${tried('mark', {mark: number(x.needed, 2)})}</small>`], [say('ic'), number(one.ic, 4)], [say('q'), number(one.q, 3)], [say('spread'), one.spread == null ? '' : html`${rise(one.spread)} <small>${each(x)} \u00b7 t ${number(one.spread_t, 2)}</small>`], [say('hit'), Researches.plain(one.hit_rate, 0)], [say('better'), say('better_' + one.better)]]);
  }
  function spans(one) {
    const rows = one.spans.map((span) => ({...span, name: Researches.months(span.from, span.to)}));
    return DataTable.render('factor-spans', {label: say('spans'), rows, key: (span) => span.from, plain: true, columns: [{key: 'name', word: tried('span'), say: (span) => span.name}, {key: 'ic', word: say('ic'), width: 'number', say: (span) => number(span.ic, 3)}, {key: 'spread', word: say('spread'), width: 'figures', say: (span) => rise(span.spread)}]});
  }
  function opened(x, key) {
    const one = x.factors.find((y) => y.factor === key);
    if (!one) return null;
    const near = one.alike.map((factor) => x.factors.some((y) => y.factor === factor) ? btnAttrs(nameOf({factor}), 'card', factor, 'button compact') : html`<span>${nameOf({factor})}</span>`);
    const measures = held([[tried('t'), html`${number(one.t, 2)} <small>${tried('mark', {mark: number(x.needed, 2)})}</small>`], [say('ic'), number(one.ic, 3)], [say('spread'), rise(one.spread)]]);
    return {name: nameOf(one), state: stateOf(one), measures, body: html`${Panel.facts([{title: say('about'), rows: about(one)}, {title: html`${tried('ended')} <small class="num">${Researches.span(x)}</small>`, rows: came(one, x)}])}${Panel.section(say('spans'), spans(one))}${near.length ? Panel.section(say('alike'), html`<p class="factor-alike">${near}</p>`) : ''}`};
  }

  /* ---- the page ---- */
  function page() {
    const head = objectHead(t(dockWord('factor')), '', '', '', [], {plain: true, views: ''}), {value, error} = Researches.factors(hashParams().get('test')), again = btn(t('Try again'), 'researches-again');
    if (error) return html`${head}${notRead(say('not_read'), error, '', again)}`;
    if (!value) return html`${head}<div class="page-column">${table()}</div>`;
    const {studies, test: x, running} = value, study = x && studies.find((one) => one.study === x.study);
    S.papersAt = value.papers_at;
    if (!study) return html`${head}${emptyState(running ? say('under_way') : say('none'), '', 'page-empty', '', {ic: 'bars', ask: running ? '' : say('none_ask')})}`;
    Panel.follow({tables: ['factors'], read: (key) => opened(x, key)});
    return html`${head}<div class="page-column"><div>${Board.title(titleOf(study), say('ahead', {n: count(x.horizon)}))}${Researches.question(study.question, [x])}</div>${figures(study, x)}${picture(x, KINDS[S.kind])}${table(studies, study, x)}</div>`;
  }
  const lead = (value) => { const [test, card] = value.split(':'); navigate('factor', {test, card}); };
  return {shows, page, drawn, lead, show: (kind) => { S.kind = kind; patchMain(); }, choose: (test) => { replaceHash({test, card: ''}); patchMain(); }};
})();

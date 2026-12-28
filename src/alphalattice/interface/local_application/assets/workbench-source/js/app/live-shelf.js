/* The Plugins page: what AlphaLattice is made of (`/api/workbench/plugins`), a row each under its kind. The tools stand first and
 * whole, those used most at the top; of every other kind a few, and all of them once it is chosen or something is looked for. A
 * switch stands only where the Host turns the part on and off, and asks before it does; elsewhere a word says how it stands. One
 * opened says what to ask of it, how its figures are worked out, what it may read, write and reach, and what it is not for; a
 * capability has its run form last (`LivePlugins`). */
const LiveShelf = (() => {
  const LIST = 'plugins', S = {state: '', words: ''}, say = (key, slots) => t('workbench.page.plugins_' + key, slots), asked = (key) => hashParams().get(key) || '';
  const shows = () => app.page === LIST, counted = (n, key) => t(`workbench.page.plugins_${key}`, {n: count(n)});
  const FAMILY = Object.keys(Board.KINDS.family), FEW = {strategy: 4, factor: 4, model: 4}, STATES = {on: (x) => x.on === true, off: (x) => x.on === false};
  const sized = ({kind, parts}) => kind === 'known' ? parts.reduce((n, x) => n + x.entries.length, 0) : parts.length;
  const read = () => Researches.plugins(), unread = (error) => notRead(say('not_read'), error, '', btn(t('Try again'), 'researches-again'));
  const keyOf = (kind, x) => `${kind}:${x.id}`;

  /* ---- the list ---- */
  const offered = (x) => x.switch || x.package; // each named by the Host, where it offers the turn
  /* A press asks first, so the switch shows what stands until the Host has turned it. */
  const turner = (kind, x) => offered(x) ? btnAttrs('', 'plugin-turn', keyOf(kind, x), 'switch', html`role="switch" aria-checked="${x.on}" aria-label="${say('switch', {name: x.name})}"`) : '';
  const verdict = (x) => x.judged && x.judged !== 'none' ? t('workbench.page.judged_' + x.judged) : '';
  /* How much of it there is, as a figure; or, quieter, how it stands. */
  function ends(kind, x) {
    if (kind === 'tool') return x.uses ? counted(x.uses, 'uses') : '';
    if (kind === 'known') return counted(x.entries.length, 'entries');
    const words = [verdict(x), offered(x) ? '' : say('state_' + x.state)].filter(Boolean).join(' \u00b7 ');
    return words && html`<span class="muted">${words}</span>`;
  }
  const row = (kind) => (x) => ({glyph: x.glyph, name: x.name, tags: x.reaches?.length && kind === 'tool' ? [say('online')] : [], says: x.says, end: ends(kind, x), turn: turner(kind, x), to: {card: keyOf(kind, x), kind: '', capability: ''}});
  const heard = (x) => [x.name, x.says, ...(x.asks || []), ...(x.entries || []).map((one) => one.title)].join(' ').toLocaleLowerCase();
  function section({kind, parts}, days) {
    const words = S.words.trim().toLocaleLowerCase(), looked = words || S.state, rows = parts.filter((x) => (!S.state || STATES[S.state](x)) && (!words || heard(x).includes(words)));
    if (kind === 'tool') rows.sort((a, b) => (b.uses || 0) - (a.uses || 0));
    if (kind === 'factor') rows.sort((a, b) => FAMILY.indexOf(a.family) - FAMILY.indexOf(b.family)); // a workspace's own have none and stand first
    if (!rows.length) return '';
    const whole = looked || asked('kind') === kind || !FEW[kind], shown = whole ? rows : rows.slice(0, FEW[kind]), n = looked ? rows.length : sized({kind, parts});
    const note = kind === 'tool' && rows.some((x) => x.uses) ? say('by_use', {n: count(days)}) : '', all = shown.length < rows.length ? btn(say('all_n', {n: count(rows.length)}), 'plugin-kind', kind, 'text-btn') : '';
    return html`<section class="plugin-kind"><header class="plugin-head"><h2>${say('kind_' + kind)}</h2><span class="num">${count(n)}</span>${note ? html`<span>\u00b7 ${note}</span>` : ''}${all}</header>${Board.shelf(say('kind_' + kind), LIST, shown.map(row(kind)))}</section>`;
  }
  function list({kinds, days, lost}) {
    const now = kinds.some(({kind}) => kind === asked('kind')) ? asked('kind') : '', all = kinds.reduce((n, one) => n + sized(one), 0);
    const chosen = Board.choose(say('kinds'), 'plugin-kind', now, [['', say('kind_all'), all], ...kinds.map((one) => [one.kind, say('kind_' + one.kind), sized(one)])]);
    const state = picker('pluginState', [['', say('any_state')], ['on', say('state_in_use')], ['off', say('state_available')]].map(([value, title]) => ({value, title})), {action: 'plugin-state', selected: S.state, label: say('state')});
    const drawn = kinds.filter(({kind}) => !now || kind === now).map((one) => section(one, days)).filter(Boolean);
    return html`<div class="table-controls">${chosen}${state}${DataTable.field(LIST, say('look'), S.words)}</div>${drawn.length ? drawn : html`<p class="page-none">${say('not_found')}</p>`}${Board.lost(lost)}`;
  }

  /* ---- one of them ---- */
  const lines = (rows) => html`<ul class="plugin-lines">${rows.map(([said, end]) => html`<li><span>${said}</span>${end ? html`<span class="plugin-end">${end}</span>` : ''}</li>`)}</ul>`;
  const part = (name, body) => html`<section class="plugin-part"><h2>${name}</h2>${body}</section>`;
  /* What it may read and write, a thing a line, and what it asks on the network, a host by its own name, which is said even where it is nothing. */
  function may({reads = [], writes = [], reaches = []}) {
    const how = (thing) => !writes.includes(thing) ? say('reads_only') : say(reads.includes(thing) ? 'reads_writes' : 'writes');
    return lines([...[...new Set([...reads, ...writes])].map((thing) => [say('thing_' + thing.toLowerCase()), how(thing)]), [say('network'), reaches.length ? reaches.map((one) => one.includes('.') ? one : say('reach_' + one.toLowerCase())).join(' \u00b7 ') : say('reach_none')]]);
  }
  const asks = (all) => lines(all.map((one) => [one, btnAttrs(icon('copy'), 'copy-text', one, 'icon-btn', html`aria-label="${say('copy')}" data-tip="${say('copy')}"`)]));
  const figure = (x) => html`<div class="plugin-figure"><div><small>${say('you_ask')}</small><p>${x.asks[0]}</p></div>${icon('arrow')}<div class="plugin-answer"><small>${say('you_get')}</small>${picture(x.picture, x.says)}</div></div>`;
  /* Why one of the workspace's own models cannot be put to use yet: a check it fails, or no trial of it that passed. */
  const barred = (kind, x) => kind === 'model' && x.own && !x.on && !x.switch;
  function bar(x) {
    const {value, error} = Researches.checked(), own = value?.models.find((one) => one.model_id === x.id), failed = own?.contract?.findings.find((one) => one.code);
    if (error && !value) return unread(error);
    return value ? html`<p>${!own?.contract ? say('model_unread') : failed ? say('model_fails', {check: say('check_' + failed.check)}) : say(x.trial ? 'model_trial_failed' : 'model_untried')}</p>` : Board.held();
  }
  /* The page a part of a kind has of its own. */
  const AWAY = {strategy: 'strategies', factor: 'factor', model: 'alpha', source: 'data'};
  function facts(kind, x, days) {
    const made = x.own || kind === 'strategy' && x.file ? 'own' : ['source', 'app'].includes(kind) ? '' : 'ours', plain = ['built_in', 'own'].includes(x.state);
    const known = [[say('kind'), say('kind_' + kind)], x.family && [say('family'), t(Board.KINDS.family.words + x.family)], x.takes?.length && [say('takes'), x.takes.map((one) => say('takes_' + one.toLowerCase())).join(I18N.zh ? '\u3001' : ', ').replace(/^./, (one) => one.toUpperCase())], made && [say('source'), say('state_' + (made === 'own' ? 'own' : 'built_in'))], x.state && !plain && [say('state'), say('state_' + x.state)], verdict(x) && [say('judged'), verdict(x)], x.trial && [say('trial'), html`<span class="num">${LiveToday.dayOnly(x.trial.at)}</span> \u00b7 ${t('workbench.page.judged_' + (x.trial.passed ? 'passed' : 'failed'))}`]].filter(Boolean);
    const used = kind === 'tool' && x.uses !== null ? part(say('last_days', {n: count(days)}), kv([[say('used'), counted(x.uses, 'uses')]], 'side-props')) : '';
    return html`<aside class="plugin-side">${part(say('facts'), kv(known, 'side-props'))}${used}${AWAY[kind] ? link(say('to_' + kind), AWAY[kind], 'text-btn') : ''}</aside>`;
  }
  const entries = (all) => html`<div class="plugin-entries">${all.map((one) => html`<details><summary>${icon('chevron')}<span>${one.title}</span></summary><p>${one.claim}</p></details>`)}</div>`;
  /* The methods a tool's figures rest on, a line each: how one is worked out, when it fails, an example and its papers open under it. */
  function method(x) {
    const papers = html`${x.ours ? html`<p>${x.ours}</p>` : ''}${x.sources.map((one) => html`<p><a href="${one.address}" target="_blank" rel="noopener noreferrer">${one.title}${icon('outside')}</a></p>`)}`;
    const rows = [[say('method_how'), x.how], [say('method_assumes'), x.assumes], [say('method_needs'), x.needs], x.parts.length && [say('method_parts'), x.parts.join(I18N.zh ? '\u3001' : ', ')], [say('method_fails'), html`<p>${x.fails.when}</p><p><b>${say('method_seen')}</b> ${x.fails.seen}</p><p><b>${say('method_then')}</b> ${x.fails.then}</p>`], x.example && [say('method_example'), x.example], [say('source'), papers]].filter(Boolean);
    return html`<dl class="plugin-method">${rows.map(([name, said]) => html`<dt>${name}</dt><dd>${said}</dd>`)}</dl>`;
  }
  const worked = (all, told) => html`<div class="plugin-entries">${all.map(({id, when}) => html`<details><summary>${icon('chevron')}<span>${told[id].name}</span>${when ? html`<span class="plugin-end">${when.replace(/[.\u3002]$/, '')}</span>` : ''}</summary><p>${told[id].gives}</p>${method(told[id])}</details>`)}</div>`;
  /* The part the address names: by its own key, or a capability by its id, as addresses had it before. */
  function named({kinds}) {
    const key = Board.opened(), own = asked('capability');
    for (const {kind, parts} of kinds) for (const x of parts) if (own ? x.capability && x.id === own : keyOf(kind, x) === key) return {kind, x};
    return {};
  }
  function one({kind, x}, days, methods) {
    const body = [barred(kind, x) && part(say('barred'), bar(x)), x.picture && figure(x), x.asks?.length && part(say('asks'), asks(x.asks)), kind === 'factor' && !x.own && !x.capability && part(say('how'), html`<p>${LiveFactors.worked({factor: x.id})}</p>`), x.methods?.length && part(say('methods'), worked(x.methods, methods)), (x.reads || x.writes) && part(say('may'), may(x)), x.unfit && part(say('unfit'), html`<p>${x.unfit}</p>`), x.entries && part(say('contents'), entries(x.entries)), x.capability && LivePlugins.form(x.id)].filter(Boolean);
    return html`<div class="page-column is-thing"><div class="plugin-open"><div>${body}</div>${facts(kind, x, days)}</div></div>`;
  }

  /* ---- the page ---- */
  function page() {
    const {value, error} = read(), away = Board.opened() || asked('capability'), {kind, x} = value && away ? named(value) : {};
    const name = x ? html`<span class="shelf-tile" aria-hidden="true">${glyph(x.glyph)}</span><span>${x.name}</span>` : html`<span class="kind is-tile is-blue" aria-hidden="true">${icon('blocks')}</span>${t(dockWord(LIST))}`;
    const head = objectHead(name, '', x ? turner(kind, x) : '', x ? html`<span class="plugin-says">${x.says}</span>` : '', [], {object: true, cls: away ? 'is-thing is-told' : 'is-thing is-place'});
    if (error && !value) return html`${head}${unread(error)}`;
    if (!value) return html`${head}<div class="page-column is-thing" aria-busy="true">${Board.held()}</div>`;
    if (away) return x ? html`${head}${one({kind, x}, value.days, value.methods)}` : html`${head}${emptyState(say('gone'), btn(say('back'), 'plugin-kind', '', 'button'))}`;
    return html`${head}<div class="page-column is-thing" data-shelf>${list(value)}</div>`;
  }
  /* Typing repaints what is listed and leaves the field it is typed in. */
  function look(words) {
    S.words = words;
    const at = $('#main [data-shelf]'), {value} = read();
    if (!at || !value) return patchMain();
    const next = document.createElement('div');
    next.innerHTML = list(value);
    for (const old of [...at.children].slice(1)) old.remove();
    at.append(...[...next.children].slice(1));
  }

  /* ---- a part turned on or off ---- */
  let asking = null;
  function turn(key) {
    const all = (read().value?.kinds || []).flatMap(({kind, parts}) => parts.map((x) => ({kind, x}))), held = all.filter(({kind, x}) => keyOf(kind, x) === key)[0];
    if (!held || !offered(held.x)) return;
    const {kind, x} = held;
    if (x.package) return LiveActivation.turn(x.package);
    asking = x.switch;
    alertDialog(say(x.on ? 'turn_off' : 'turn_on', {name: x.name}), say(`${kind}_${x.on ? 'off' : 'on'}_says`), html`${btn(t('Cancel'), 'close', '', 'button')}${btn(say(x.on ? 'off_now' : 'on_now'), 'plugin-turned', '', 'button primary', true)}`);
  }
  async function turned() {
    const request = asking;
    asking = null; closeDialog();
    if (!request || !Data.offers(request.operation)) return;
    try { await Data.post(Data.route(request.operation), request); notify(say('turned')); }
    catch (e) { const code = String(e.body?.failure_code || e.message).split(':')[0]; alertDialog(say('not_turned'), e.body?.detail ? t(e.body.detail) : explainCode(code) || code, btn(t('Close'), 'close', '', 'button')); }
    finally { Researches.again(); }
  }
  const kind = (chosen) => { S.words = ''; S.state = ''; navigate(LIST, {kind: chosen, card: '', capability: ''}, {replace: true}); };
  return {shows, page, look, turn, turned, kind, state: (state) => { S.state = state; patchMain(); }};
})();

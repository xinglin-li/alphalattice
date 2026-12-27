/* The team: who does the research, and by which instructions (`/api/workbench/team`). A list of the members and one of the
 * skills, each a row: its mark, its name, what it does and how many works it took part in. One opened has its versions at the
 * left and, at the right, the text of the one chosen, or two beside one another with what went and what came, or the works done
 * under it. The page changes nothing: its menu copies the sentence that asks the agent for a change or for an earlier text. */
const LiveMembers = (() => {
  const say = (key, slots) => t('workbench.page.team_' + key, slots), counted = (n, key) => countText(n, `workbench.page.team_${key}_one`, `workbench.page.team_${key}`);
  const shows = () => app.page === 'members', asked = (key) => hashParams().get(key) || '';
  /* What the product calls its own; any other goes by the name and the line its author gave it. */
  const OURS = {__proto__: null, 'AGENTS.md': 'lead', alphalattice_evidence_analyst: 'analyst', alphalattice_cro: 'reviewer', alphalattice_committee_cro: 'committee', alphalattice_alpha: 'signal', alphalattice_risk: 'risk', alphalattice_factor: 'factor', alphalattice_portfolio: 'portfolio', alphalattice_data: 'data', alphalattice_maintainer: 'keeper', 'alphalattice-research': 'research', 'alphalattice-maintenance': 'upkeep'};
  const kindOf = (x) => OURS[x.key] || 'own', nameOf = (x) => OURS[x.key] ? say('name_' + OURS[x.key]) : x.name, does = (x) => OURS[x.key] ? say('does_' + OURS[x.key]) : x.says;
  const numbered = (n) => say('version_n', {n: count(n)}), joined = (all) => all.join(I18N.zh ? '\u3001' : ', ');
  /* What is out of the ordinary has a word beside the name: a text that is no longer ours, one the person made, and one that is gone. */
  const marks = (x) => [x.source !== 'ours' && say('source_' + x.source), !x.stands && say('gone')].filter(Boolean);
  const unread = (error) => notRead(say('not_read'), error, '', btn(t('Try again'), 'researches-again'));

  /* ---- everyone ---- */
  const FAMILIES = {'': 'agent', skill: 'skill'}, WORDS = {agent: 'members', skill: 'skills'};
  const tabs = (all, now) => tabStrip(t(dockWord('members')), Object.entries(FAMILIES).map(([kind, family]) => ({word: say(WORDS[family]), action: 'member-kind', value: kind, on: family === now, count: count(all.filter((x) => x.family === family).length)})));
  function list({members}) {
    const now = FAMILIES[asked('kind')] || 'agent', rows = members.filter((x) => x.family === now).sort((a, b) => b.stands - a.stands || b.known - a.known || b.works - a.works || nameOf(a).localeCompare(nameOf(b), I18N.locale));
    const row = (x) => ({mark: ['member', kindOf(x)], name: nameOf(x), tags: marks(x), says: does(x), end: x.known ? counted(x.works, 'works') : '', to: {card: x.id, part: '', kind: ''}});
    return {head: tabs(members, now), body: html`<p class="page-note">${say('scope')}</p>${Board.shelf(say(WORDS[now]), 'members', rows.map(row))}`};
  }

  /* ---- one of them ---- */
  const VIEWS = ['', 'compare', 'works'], EVERY = 'all', viewNow = () => VIEWS.includes(asked('part')) ? asked('part') : '';
  /* What is asked of the Host: the version in view, which of its texts and, side by side, the version it is held against: the one
   * before it until another is chosen. */
  const read = (id) => Researches.member({member: id, version: Number(asked('version')) || '', text: asked('text'), against: viewNow() === 'compare' ? Number(asked('against')) || 'before' : ''});
  const sides = (x) => ({now: x.shown.number, against: x.against?.number || 0});
  /* The lines at the head of a file in words. A tool is what the member may do with it; of the commands it may run, where they are
   * named one by one, how many. */
  const TOOLS = {__proto__: null, Read: 'read', Grep: 'search', Glob: 'find', Write: 'write', Edit: 'edit', Bash: 'run'}, EFFORTS = new Set(['low', 'medium', 'high', 'xhigh', 'max']);
  function mayDo(line) {
    const all = line.split(/,\s*(?![^(]*\))/), named = all.filter((one) => one.startsWith('Bash(')), free = all.filter((one) => !one.startsWith('Bash('));
    return joined([...free.map((one) => TOOLS[one] ? say('tool_' + TOOLS[one]) : one), ...(named.length ? [counted(named.length, 'tool_named')] : [])]);
  }
  const SAID = {model: (value) => /^[a-z]+$/.test(value) ? value[0].toUpperCase() + value.slice(1) : value, effort: (value) => EFFORTS.has(value) ? say('effort_' + value) : value, tools: mayDo};
  /* What the apps take from there, told apart where it is not one. */
  function taken(heads, key) {
    const by = new Map(), face = SAID[key] || ((value) => value);
    for (const head of heads.filter((one) => one[key])) by.set(face(head[key]), [...by.get(face(head[key])) || [], head.app]);
    return joined([...by].map(([value, apps]) => by.size > 1 ? `${value}${I18N.zh ? '\uff08' : ' ('}${joined(apps)}${I18N.zh ? '\uff09' : ')'}` : value));
  }
  const MOST = 3, apps = (x) => x.apps.length > MOST ? html`<span class="hint" data-tip="${joined(x.apps)}" tabindex="0">${say('apps_n', {n: count(x.apps.length)})}</span>` : joined(x.apps);
  const fact = (name, value) => value ? html`<span class="thing-fact">${name} <b>${value}</b></span>` : '';
  const headed = (x) => html`${fact(say('source'), say('source_' + x.source))}${x.stands ? '' : fact('', say('gone'))}${fact(say('model'), taken(x.heads, 'model'))}${fact(say('apps'), x.apps.length ? apps(x) : '')}`;

  /* What a version did to the one before it, in figures: its author wrote no reason. */
  function moved({shown, change}) {
    if (!change) return say(shown.number === 1 ? 'first' : 'before_unread');
    const lines = [change.added && counted(change.added, 'added'), change.removed && counted(change.removed, 'removed')].filter(Boolean), facts = change.facts.map((key) => say('fact_' + key));
    if (change.apps) facts.push(say('apps'));
    return joined([...lines, ...(facts.length ? [say('moved', {what: joined(facts)})] : [])]) || say('settings_only');
  }
  const stands = (x, version) => x.stands && version.number === x.version;
  const done = (x, version) => version.works ? link(counted(version.works, 'works'), 'members', 'text-btn', {card: x.id, part: 'works', version: version.number}) : say('no_works');
  /* What stands over a version: itself, its day, what it changed, the works under it and how they were judged; and the lines at the
   * head of its file, all of them for one version and those that differ for two. What moved between two stands once, over both. */
  function over(x, side, other = null) {
    const version = x.versions.find((one) => one.number === side.number), heads = ['model', 'effort', 'tools'].map((key) => [key, taken(side.heads, key), other && taken(other.heads, key)]).filter(([key, value, was]) => other ? value !== was : value && key !== 'model');
    return html`<div class="is-own">${kv([...(other ? [[say('version'), html`${numbered(version.number)}${stands(x, version) ? html` <span class="page-note">${say('current')}</span>` : ''}`]] : [[say('duty'), does(x)]]), [say('changed_at'), exactly(version.at)], ...(other ? [] : [[say('changed'), moved(x)]]), [x.known ? say('took_part') : say('meanwhile'), done(x, version)], [say('judged'), say('not_judged')], ...heads.map(([key, value]) => [say('fact_' + key), value || say('no_fact')])])}</div>`;
  }
  const text = (value) => html`<div class="team-text owner-text">${value}</div>`, lost = (side) => html`<p class="page-none">${say('lost_' + side.lost)}</p>`;

  /* Two versions line by line: the earlier as it stood, and the later with what went struck out and what came. A long run that is the
   * same in both is folded but for the lines beside a change. */
  const NEAR = 3, words = (all) => html`${all.map(([kind, said]) => kind === 'same' ? said : kind === 'gone' ? html`<del class="loss">${said}</del>` : html`<ins class="gain">${said}</ins>`)}`;
  const pair = (left, right, cls = '') => html`<div class="team-pair${cls}"><div>${left}</div><div>${right}</div></div>`;
  function same(whole, first, last) {
    const lines = whole.split(/(?<=\n)/), head = first ? 0 : NEAR, tail = last ? 0 : NEAR;
    if (lines.length <= head + tail + NEAR) return pair(whole, whole);
    const cut = (from, to) => lines.slice(from, to).join(''), [a, b, c] = [cut(0, head), cut(head, lines.length - tail), cut(lines.length - tail)];
    return html`${a ? pair(a, a) : ''}<details class="team-same"><summary>${icon('chevron')}${say('same_n', {n: count(lines.length - head - tail)})}</summary>${pair(b, b)}</details>${c ? pair(c, c) : ''}`;
  }
  const beside = (all) => html`<div class="team-text owner-text is-pair">${all.map((one, i) => one.same !== undefined ? same(one.same, !i, i === all.length - 1) : pair(one.old, words(one.words), ' is-moved'))}</div>`;

  /* The texts a version is made of, where it has more than one: what an app is told, what the person added, the files of a skill. */
  function chooser(x) {
    if (x.texts.length < 2) return '';
    const place = ({key}) => key.split('.')[0], twice = (one) => x.texts.filter((other) => place(other) === place(one)).length > 1, titled = (one) => one.addition ? say('addition') : one.name || say('own_text');
    const told = (one) => one.apps.length > 1 ? say('apps_n', {n: count(one.apps.length)}) : one.apps[0];
    return picker('memberPart', x.texts.map((one) => ({value: one.key, title: titled(one), ...(twice(one) ? {meta: joined(one.apps), trigger: `${titled(one)} \u00b7 ${told(one)}`} : {})})), {action: 'member-part', selected: x.text, label: say('part')});
  }
  const part = (name, body, tools = '') => html`<section class="team-part"><header class="team-head"><h2>${name}</h2>${tools}</header>${body}</section>`;
  function shown(x) {
    const view = viewNow(), {now} = sides(x);
    if (view === 'works') return part(every() ? say('every_version') : numbered(now), html`${x.known ? '' : html`<p class="page-note">${say('meanwhile_why')}</p>`}${LiveRecord.under({member: x.id, version: every() ? '' : now}, numbered)}`);
    if (!x.against) return html`${part(numbered(now), over(x, x.shown))}${part(say('body'), x.shown.lost ? lost(x.shown) : text(x.shown.text), chooser(x))}`;
    const alike = (all) => all.every((one) => one.same !== undefined);
    const body = !alike(x.passages) ? beside(x.passages) : x.shown.text ? html`<p class="page-note">${say('alike')}</p>${text(x.shown.text)}` : lost(x.shown.lost ? x.shown : x.against);
    return html`${part(say('compared', {a: count(x.against.number), b: count(now)}), html`<div class="team-two">${over(x, x.against, x.shown)}${over(x, x.shown, x.against)}</div>`, html`<span class="page-note">${moved(x)}</span>`)}${alike(x.described) ? '' : part(say('fact_description'), beside(x.described))}${part(say('body'), body, chooser(x))}`;
  }
  /* The works under every version are listed until one is chosen. */
  const every = () => viewNow() === 'works' && !Number(asked('version'));
  /* Its versions, the newest first. Side by side, each has two halves that say which of the two it is. */
  function versions(x) {
    const {now, against} = sides(x), half = (one, key, on) => btnAttrs('', 'member-' + key, one.number, `team-half is-${key}`, html`aria-pressed="${on}" aria-label="${say('as_' + key, {n: count(one.number)})}" data-tip="${say('as_' + key, {n: count(one.number)})}"`);
    const face = (name, value, on, works, day) => btnAttrs(html`<b>${name}${works && !against ? html`<small class="num">${counted(works, 'works')}</small>` : ''}</b>${day ? html`<small class="num">${exactly(day)}</small>` : ''}`, 'member-version', value, 'team-face', on ? 'aria-current="true"' : '');
    const row = (one) => { const on = !every() && one.number === now; return html`<li class="team-version${on ? ' is-now' : one.number === against ? ' is-against' : ''}">${face(html`<span>${numbered(one.number)}</span>${stands(x, one) ? html`<span class="kind is-grey">${say('current')}</span>` : ''}`, one.number, on, one.works, one.at)}${against ? html`<span class="team-halves">${half(one, 'against', one.number === against)}${half(one, 'version', on)}</span>` : ''}</li>`; };
    return html`<nav class="team-versions" aria-label="${say('versions')}"><h2>${say('versions')}</h2><ol>${viewNow() === 'works' ? html`<li class="team-version${every() ? ' is-now' : ''}">${face(html`<span>${say('every_version')}</span>`, EVERY, every(), x.works)}</li>` : ''}${x.versions.map(row)}</ol></nav>`;
  }
  function one(id) {
    const {value: x, error} = read(id), named = x || Researches.team().value?.members.find((other) => other.id === id), view = viewNow();
    const name = named ? html`${Board.tile('member', kindOf(named))}${nameOf(named)}` : t(dockWord('members'));
    const strip = x ? tabStrip(say('views'), VIEWS.filter((key) => key !== 'compare' || x.versions.length > 1).map((key) => ({word: key === 'works' && !x.known ? say('meanwhile') : say('view_' + (key || 'text')), action: 'member-view', value: key, on: key === view, count: key === 'works' ? count(x.works) : ''}))) : '';
    const older = x && sides(x).now !== x.version, tools = x ? [{ic: 'copy', action: 'member-ask', value: 'change', word: say('ask_change'), why: say('ask_why')}, ...(older && x.shown.text ? [{ic: 'history', action: 'member-ask', value: 'restore', word: say('ask_restore', {n: count(sides(x).now)}), why: say('ask_why')}] : [])] : [];
    const head = objectHead(name, '', '', x ? headed(x) : '', tools, {object: true, cls: 'is-thing', views: strip});
    if (!x) return html`${head}${error ? unread(error) : html`<div class="page-column is-thing" aria-busy="true">${Board.held()}</div>`}`;
    return html`${head}<div class="page-column is-thing"><div class="team-open">${versions(x)}<div class="team-one">${shown(x)}</div></div></div>`;
  }

  /* ---- the page ---- */
  function page() {
    if (Board.opened()) return one(Board.opened());
    const {value, error} = Researches.team(), {head = '', body = ''} = value?.members.length ? list(value) : {};
    const top = objectHead(html`<span class="kind is-tile is-blue" aria-hidden="true">${icon('team')}</span>${t(dockWord('members'))}`, '', '', '', [], {object: true, cls: 'is-thing is-place', views: head});
    if (error && !value) return html`${top}${unread(error)}`;
    if (!value) return html`${top}<div class="page-column is-thing" aria-busy="true">${Board.held()}</div>`;
    return html`${top}${body ? html`<div class="page-column is-thing">${body}</div>` : emptyState(say('none'), '', 'page-empty', '', {ic: 'team', ask: Researches.say('none_ask')})}`;
  }
  const to = (update) => { replaceHash(update); patchMain(); };
  /* A version chosen for one side that stands on the other one changes places with it: no version stands on both. */
  function swapped(side, chosen) {
    const x = read(Board.opened()).value, {now, against} = x ? sides(x) : {}, [here, there] = side === 'version' ? [now, against] : [against, now];
    return here && there && here === Number(chosen) ? {[side]: there} : {};
  }
  /* What a press on the menu copies: the sentence that asks for a change, or for the text in view to stand again. */
  function ask(what) {
    const x = read(Board.opened()).value;
    if (x) copyText(what === 'restore' ? `${say('asks_restore', {name: nameOf(x), n: count(x.shown.number)})}\n\n${x.shown.text}` : say('asks_change', {name: nameOf(x)}));
  }
  return {shows, page, nameOf, ask, kind: (kind) => to({kind}), view: (part) => Panel.choose(part),
    version: (version) => to({version, ...swapped('against', version)}), against: (against) => to({against, ...swapped('version', against)}), text: (text) => to({text})};
})();

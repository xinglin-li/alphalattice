/* What the agents learned (`/api/workbench/lessons`): how much was condensed into how much in one sentence, then a list of the
 * lessons and the one of it that is read beside it. A row has its sentence whole, how it stands, what it is about and the work it came from; one opened has the later works that found it true or false,
 * and those that were handed the work it came from. The second list is what the person asked of every research, in their own
 * words. The page changes one thing: a press takes such a request back. */
const LiveLearned = (() => {
  const S = {pages: 1, side: '', worked: 1, sending: false, led: null, drawn: null};
  const say = (key, slots) => t('workbench.page.learned_' + key, slots), shows = () => app.page === 'experience', asked = (key) => hashParams().get(key) || '';
  const SIDES = ['all', '', 'verified', 'unverified', 'broken'], sideWord = (key) => say(key ? 'is_' + key : 'stands'), onDirections = () => asked('kind') === 'directions';
  const onDay = (iso) => iso ? aged(iso, LiveToday.dayOnly(dayOf(iso))) : say('undated');
  const joined = (all) => html`${all.map((x, i) => html`${i ? ' \u00b7 ' : ''}${x}`)}`;

  /* ---- what is read ---- */
  const rowsOf = (all) => all.flatMap((x) => x.value?.rows || []);
  /* The list on screen: the state chosen, else the one that holds the lesson the address names, so that a refuted one is found too. */
  function side() {
    const id = Board.opened();
    if (S.side || !id) return S.side;
    if (S.led?.id !== id) {
      if (S.drawn && rowsOf(S.drawn.pages).some((x) => x.id === id)) S.led = {id, side: S.drawn.side};
      else { const x = Researches.lessons({lesson: id}).value?.opened; if (!x) return ''; S.led = {id, side: x.state === 'broken' ? 'broken' : ''}; }
    }
    return S.led.side;
  }
  /* The pages of one read, each going on where the one before it ended. */
  function pagesOf(first, asked, n) {
    const all = [first];
    while (all.length < n && all.at(-1).value?.after) all.push(Researches.lessons({...asked, from: all.at(-1).value.after}));
    return all;
  }
  /* What is on screen is of one place in the log: the list, the lesson read beside it and the works behind a number are asked for at
   * the place its first page was read at. When the log has moved on, all of it is read again and drawn when it is whole. */
  function now() {
    const shown = side(), state = shown, first = Researches.lessons({state}), id = Board.opened(), of = hashParams().get('part') || '', asked = [shown, id, of, S.pages, S.worked].join(' ');
    if (!first.value) return {side: shown, first, pages: [first], one: null, works: null};
    const {at, opened} = first.value, pages = pagesOf(first, {state}, S.pages), behind = ['taught', 'handed'].includes(of);
    const one = !id || opened?.id === id ? first : Researches.lessons({lesson: id, at});
    const works = behind ? pagesOf(Researches.lessons({works: of, at}), {works: of}, S.worked) : null;
    const next = {asked, side: shown, first, pages, one, works}, whole = [...pages, one, ...(works || [])].every((x) => x.value || x.error);
    if (whole || S.drawn?.asked !== asked) S.drawn = {...next, first: {...first}, pages: pages.map((x) => ({...x})), one: {...one}, works: works?.map((x) => ({...x}))};
    return S.drawn;
  }

  /* ---- one lesson ---- */
  /* What it is about: a company by its ticker, a factor by its name, anything else in the words it was given. */
  const factor = (name) => catalogWord('workbench.page.factor_name_' + name.split('.').at(-1));
  const about = (x) => x.about.filter((one) => one.kind !== 'request').map((one) => one.kind === 'factor' && factor(one.name) ? t(factor(one.name)) : one.kind === 'instrument' ? one.name : codeWords(one.name));
  const workOf = (x) => x.work ? link(LiveRecord.nameOf(x.work), 'requests', 'text-btn', {card: x.work.id, part: '', kind: ''}) : say('work_gone');
  const row = (x) => ({name: x.said, under: html`${Board.kind('lesson', x.state)}${about(x).map((word) => html`<span class="kind is-grey">${word}</span>`)}<span>${joined([x.work ? LiveRecord.nameOf(x.work) : say('work_gone'), onDay(x.at)])}</span>`, figure: x.same > 1 ? say('same', {n: count(x.same)}) : ''});
  /* What later works found of it, the newest first: each its word, the work and its day, and why; one that said the same again has
   * the words it said it in. */
  const FOUND = {holds: ['passed', 'holds'], fails: ['failed', 'fails'], same: ['passed', 'says_same'], apart: ['none', 'apart']};
  const finding = (x) => { const [mark, word] = FOUND[x.found]; return html`<li><p class="reader-state">${Board.state(mark, say(word))}${workOf(x)}${onDay(x.at)}</p>${x.found === 'same' && x.lesson ? html`<p><q>${x.lesson}</q></p>` : ''}${x.why ? html`<p>${x.why}</p>` : ''}</li>`; };
  const works = (all) => html`<ul class="record-lines">${all.map((x) => html`<li>${workOf(x)} <span class="page-note">${onDay(x.at)}</span></li>`)}</ul>`;
  /* How many later works bore it out is the owner's count, which leaves out a join that was undone; a work that refuted it twice is one. */
  const verdict = (x) => { const yes = x.borne_out, no = new Set(x.found.filter((one) => one.found === 'fails').map((one) => one.work?.id || one.at)).size; return [yes && say('borne_out', {n: count(yes)}), no && say('refuted', {n: count(no)})].filter(Boolean).join(I18N.zh ? '\uff0c' : ', ') || say('untested'); };
  function read(x) {
    const {one: {value, error}} = S.drawn, one = value?.opened?.id === x.id ? value.opened : null;
    const parts = one && html`${Panel.section(say('later'), html`${Board.led(verdict(one))}${one.found.length ? html`<ul class="learned-found">${one.found.map(finding)}</ul>` : ''}`)}
      ${Panel.section(say('handed'), one.handed.length ? html`${works(one.handed)}<p class="page-note">${say('handed_note')}</p>` : html`<p class="page-note">${say('handed_none')}</p>`, {n: one.handed.length})}`;
    const facts = one ? [{rows: [[say('from'), workOf(one)], [say('on'), onDay(one.at)], [say('by'), one.by?.host && (PRODUCERS[one.by.host] || one.by.host)], [say('about'), joined(about(one))]].filter(([, value]) => !isBlank(value))}] : [];
    return {name: x.said, state: html`${Board.kind('lesson', x.state)}${x.same > 1 ? html`<span>${say('same', {n: count(x.same)})}</span>` : ''}`,
      body: html`<div class="reader-parts">${Panel.beside(error && !one ? notRead(say('not_read'), error) : parts || Board.held(), facts)}</div>`};
  }

  /* ---- the lessons ---- */
  /* How much was condensed into how much; each number opens what it counts, and a 0 opens nothing. No
   * line begins with the comma after a number (`\u2060`). */
  function sum({counts}) {
    const n = (key, action, value = '') => { const words = say('sum_' + key, {n: count(counts[key])}); return counts[key] ? btn(words, action, value, 'text-btn num') : words; };
    const slots = {works: n('works', 'panel-part', 'taught'), lessons: n('lessons', 'learned-side', 'all'), verified: n('verified', 'learned-side', 'verified'), handed: n('handed', 'panel-part', 'handed')};
    return html`<div class="learned-head"><p class="learned-sum">${say('sum').split(/(\{\w+\})/).map((part) => slots[part.slice(1, -1)] || part.replace(/^(?=[,;\uff0c\uff1b])/, '\u2060'))}</p><p class="page-note">${say('note')}</p></div>`;
  }
  /* The works behind a number, over the page. */
  function behind(of) {
    const all = S.drawn?.works;
    if (!all || !['taught', 'handed'].includes(of)) return null;
    const [{value, error}] = all, n = value?.counts[of === 'taught' ? 'works' : of], named = all.flatMap((x) => x.value?.works || []);
    return {name: say('works_' + of), state: value ? count(n) : '', body: error && !value ? notRead(say('not_read'), error) : value ? html`${works(named.map((work) => ({work, at: work && (work.finished_at || work.opened_at)})))}${onward(all.at(-1), 'works')}` : Board.held()};
  }
  /* The way on after a page: more of it, or the last one asked for again. */
  const onward = (last, of) => !last.value && !last.error ? Board.bar() : last.value?.after || last.error ? btn(last.error ? t('Try again') : say('more'), last.error ? 'researches-again' : 'learned-more', of, 'text-btn') : '';
  function list({side: shown, first, pages, one}) {
    const rows = rowsOf(pages), named = Board.opened() && one?.value?.opened, {counts} = first.value;
    if (named && !rows.some((x) => x.id === named.id)) rows.unshift(named);
    const each = {'': counts.verified + counts.unverified, verified: counts.verified, unverified: counts.unverified, broken: counts.broken, all: counts.lessons};
    return html`${sum(first.value)}${Reader.draw('experience', {label: sideWord(shown), part: 45, whole: true, key: (x) => x.id, rows, row, read, empty: say('none_side'), foot: onward(pages.at(-1), ''),
      lead: Board.choose(say('sides'), 'learned-side', shown, SIDES.map((x) => [x, sideWord(x), each[x]]))})}${Panel.follow({at: 'part', alone: true, read: behind})}`;
  }

  /* ---- what the person asked of every research ---- */
  function directions({directions: all}) {
    const line = (x) => html`<li><p>${x.said}</p><span class="page-note">${joined([say('since', {day: LiveToday.dayOnly(dayOf(x.said_at))}), x.handed ? say('handed_n', {n: count(x.handed)}) : say('handed_never')])}</span>${btn(say('take_back'), 'direction-back', x.id, 'button compact')}</li>`;
    return html`<div class="learned-asks">${Panel.section(say('asks'), html`${all.length ? html`<ul class="learned-directions">${all.map(line)}</ul>` : html`<p class="page-none">${say('no_directions')}</p>`}`, {n: all.length})}${toAsk(say('ask_direction'))}</div>`;
  }
  const find = (id) => S.drawn?.first.value?.directions.find((x) => x.id === id);
  function takeBack(id) {
    const x = find(id);
    if (x) openDialog(say('directions'), say('take_back_ask'), html`<p><q>${x.said}</q></p><p class="page-note">${say('take_back_note')}</p>`, html`${btn(say('take_back'), 'direction-back-commit', id, 'button primary')}`);
  }
  async function takenBack(id) {
    if (S.sending) return;
    S.sending = true;
    try {
      await Data.post(Data.route('DIRECTION_TAKE_BACK'), {operation: 'DIRECTION_TAKE_BACK', direction_id: id, direction_said: say('take_back_said')});
      closeDialog(); notify(say('taken_back')); Researches.again();
    } catch (error) { openDialog(say('directions'), say('take_back_ask'), refusedRow(error, {sent: true})); }
    finally { S.sending = false; }
  }

  /* ---- the page ---- */
  function page() {
    const shown = now(), {value, error} = shown.first, here = onDirections();
    const tabs = tabStrip(t(dockWord('experience')), [['', 'lessons', value?.counts.lessons], ['directions', 'directions', value?.directions.length]].map(([kind, word, n]) => ({word: say(word), action: 'learned-kind', value: kind, on: here === (kind === 'directions'), count: n ? count(n) : ''})));
    const head = objectHead(html`<span class="kind is-tile is-blue" aria-hidden="true">${icon('bulb')}</span>${t(dockWord('experience'))}`, '', '', '', [], {object: true, cls: 'is-thing is-place', views: tabs});
    if (error && !value) return html`${head}<div class="page-column">${Board.unread(say('not_read'), 'researches-again')}</div>`;
    if (value && !here && !value.counts.lessons) return html`${head}${emptyState(say('none'), '', 'page-empty', '', {why: html`<p class="page-note">${say('none_why')}</p>`, ask: Researches.say('none_ask')})}`;
    return html`${head}<div class="page-column is-thing"${value ? '' : ' aria-busy="true"'}>${!value ? Board.held() : here ? directions(value) : list(shown)}</div>`;
  }
  const again = (more) => { S.pages = S.worked = 1; S.led = null; replaceHash({card: '', part: '', ...more}); patchMain(); };
  const choose = (value) => { S.side = value; again({}); }, kind = (value) => again({kind: value}), more = (of) => { S[of === 'works' ? 'worked' : 'pages'] += 1; patchMain(); };
  return {shows, page, choose, kind, more, takeBack, takenBack};
})();

/* The finished works that wait for the person's word, and those that have one (`/api/workbench/words`): a list and the one of it that
 * is read. What it came to stands first, then its conclusion and its figures, as its own page draws them; beside them the person says
 * what becomes of it, and with that press the next one is read. A word changes no result: it is recorded, and told to the agent
 * whose command comes next. */
const LiveEvaluation = (() => {
  const S = {side: 'waiting', drafts: new Map(), sending: '', refused: {}, moved: 0}, TWICE = 500, WORDS = ['adopted', 'redo', 'dropped'];
  const say = (key, slots) => t('workbench.page.evaluation_' + key, slots), shows = () => app.page === 'evaluation';
  const all = () => { const {value} = Researches.words(); return value ? [...value.waiting, ...value.judged] : []; }, find = (id) => all().find((x) => x.id === id);
  /* The list on screen: the one that holds the work the address names, or the one chosen last. */
  const side = () => { const x = find(Board.opened()); return x ? x.judged ? 'judged' : 'waiting' : S.side; };

  /* ---- the word ---- */
  const stands = ({word, stage}) => html`<span class="reader-word">${say('is_' + word)}</span><span>${say(stage)}</span>`;
  const typed = (x) => S.drafts.get(x.id) ?? x.judged?.said ?? '';
  /* The word that stands, with when it was given; a sentence of the person's own if they like; and the three, one press each. */
  function form(x) {
    const {judged} = x, busy = S.sending === x.id, refused = S.refused.id === x.id ? S.refused.error : null;
    const press = (word) => btnAttrs(say(word), 'evaluation-word', `${x.id}:${word}`, 'button', html`aria-pressed="${judged?.word === word}"${busy ? ' disabled' : ''}`);
    return html`<div class="review-word">${judged ? html`<p class="reader-state">${stands(judged)}${aged(judged.said_at)}${judged.redone_by ? link(say('redone'), 'requests', 'text-btn', {card: judged.redone_by, part: ''}) : ''}</p>` : ''}
      <textarea id="evaluationSaid" class="ui-field" rows="3" maxlength="500" data-work="${x.id}" aria-label="${say('said')}" placeholder="${say('said')}"${Data.example ? ' readonly' : ''}>${typed(x)}</textarea>
      <div class="review-words" role="group" aria-label="${say('word')}">${WORDS.map(press)}</div>
      ${refused ? refusedRow(refused, {sent: true}) : ''}<p class="page-note">${say('goes')}</p></div>`;
  }
  function type(field) { S.drafts.set(field.dataset.work, field.value); }
  /* The word goes with the one the page showed, so that one given in another window meanwhile is not lost: it is refused then, and the
   * work is read with the word that stands. The next work's buttons stand where these stood, so a press again within `TWICE` ms, the
   * second of a double click, is no word on that one. */
  async function give(value) {
    const [id, word] = value.split(':'), x = find(id), said = x && typed(x).trim(), was = x?.judged;
    if (!x || S.sending || Date.now() - S.moved < TWICE || was?.word === word && (was.said || '') === said) return;
    const rows = Researches.words().value[side()], next = was ? id : rows[rows.indexOf(x) + 1]?.id || '';
    Object.assign(S, {sending: id, refused: {}, side: side()});
    patchMain();
    try {
      const {judged} = await Data.post(Data.route('RECORD_JUDGE'), {operation: 'RECORD_JUDGE', record_id: id, record_word: word, ...(said ? {record_said: said} : {}), ...(was ? {record_replaces: was.id} : {})});
      S.drafts.delete(id);
      Researches.judged(id, judged);
      S.moved = Date.now();
      if (shows()) replaceHash({card: next});
      notify(t('record.judged'));
    } catch (error) {
      S.refused = {id, error};
      if (error.body?.judged) { Researches.judged(id, error.body.judged); if (shows()) replaceHash({card: id}); }
    } finally { S.sending = ''; if (shows()) patchMain(); }
  }

  /* ---- the page ---- */
  /* A row of two lines: one that waits says what it is and what it came to, any other the word it has and how far that went. */
  const row = (x) => ({mark: Board.tile('work', x.kind), name: LiveRecord.nameOf(x), under: html`${x.judged ? stands(x.judged) : html`<span class="reader-word">${t('report.entry.kind.' + x.kind)}</span>`}${aged(x.judged?.said_at || x.finished_at)}`,
    figure: x.tries && !x.judged ? say('passed', {passed: count(x.passed), tries: count(x.tries)}) : ''});
  function read(x) {
    const {value, error} = Researches.entry(x.id), {main = html`<div class="is-answer">${Board.led(Board.bar())}</div>${Board.held()}`, facts = []} = value ? LiveRecord.brief(value) : {};
    return {name: LiveRecord.nameOf(x), state: x.asked !== x.title && x.asked, tools: link(html`${say('whole')}${icon('arrow')}`, 'requests', 'text-btn compact', {card: x.id, part: ''}),
      body: html`<div class="reader-parts">${Panel.beside(error && !value ? notRead(t('workbench.page.record_not_read'), error) : main, [{title: say('word'), body: form(x)}, ...facts], 'is-review')}</div>`};
  }
  function page() {
    const {value, error} = Researches.words(), head = objectHead(t(dockWord('evaluation')));
    if (Board.opened()) Researches.entry(Board.opened()); // the work the address names is read beside the list, not after it
    if (error && !value) return html`${head}<div class="page-column">${Board.unread(say('not_read'), 'researches-again')}</div>`;
    if (value && !all().length) return html`${head}${emptyState(say('none'), '', 'page-empty', '', {ic: 'gavel', ask: Researches.say('none_ask')})}`;
    const now = side();
    return html`${head}<div class="page-column"${value ? '' : ' aria-busy="true"'}>${Reader.draw('evaluation', {label: say(now), part: 28, stands: true, key: (x) => x.id, rows: value?.[now], row, read, empty: say('none_' + now),
      lead: value ? Board.choose(say('sides'), 'evaluation-side', now, ['waiting', 'judged'].map((x) => [x, say(x), value.counts[x]])) : ''})}</div>`;
  }
  const choose = (value) => { S.side = value; replaceHash({card: ''}); patchMain(); };
  return {shows, page, choose, type, give};
})();

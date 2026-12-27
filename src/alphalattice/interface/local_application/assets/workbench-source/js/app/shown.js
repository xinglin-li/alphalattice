/* What this page shows, told to the Host with the read it makes anyway, so that the person's agent knows what "it" is; and what
 * the agent asks the page to show. Both travel with the activity read (`live-activity.js`): the page says it in one header, never
 * in an address, and is asked in the answer. The address is `shownAddress` (router.js) alone: no search somebody typed, no
 * language, no ground.
 *
 * What is asked opens at once, as one step the browser's Back leaves; where a dialog, a question or a field that is being written
 * is open, the page's head offers it in one line, and it opens when that is pressed. */
const Shown = (() => {
  let own = ''; // the page's own name, for as long as it stands: drawn at its first word, kept nowhere, and new after a reload
  const named = () => (own ||= [...crypto.getRandomValues(new Uint8Array(16))].map((x) => x.toString(16).padStart(2, '0')).join(''));
  let last = '', touched = null, offer = null, said = null, carried = null; // the reader's last input; what waits to be pressed; what was done with the last one, until the read that `carried` it is answered
  const touch = (event) => { if (event.isTrusted) touched = Date.now(); };
  const hear = (root) => { for (const kind of ['pointerdown', 'keydown', 'wheel', 'touchmove']) root.addEventListener(kind, touch, {capture: true, passive: true}); };
  function says() {
    const q = new URLSearchParams({id: named(), at: shownAddress()});
    if (document.hidden) q.set('hidden', '1');
    if (touched !== null) q.set('idle', String(Math.min(999999, Math.max(0, Math.round((Date.now() - touched) / 1000)))));
    carried = said;
    if (said) q.set(said.how, said.id);
    return q.toString();
  }
  function open(asked) {
    const {page, ...keys} = asked.address;
    navigate(page, keys);
  }
  /* A question an agent asked, whose choices stand in view. */
  const asks = () => Boolean(document.querySelector('[data-action="question-answer"]'));
  /* The answer to the read that said it: the Host has heard, and `asked` is what it asks now, with each read until it hears. */
  function heard(asked) {
    if (said === carried) said = null;
    if (!asked || asked.id === last || !ROUTES[asked.address?.page]) return;
    last = asked.id;
    const busy = LiveActivity.busy() || asks();
    said = {id: asked.id, how: busy ? 'offered' : 'opened'};
    offer = busy ? asked : null;
    if (busy) Window.renderTop(); else open(asked);
  }
  function press() { const asked = offer; offer = null; if (asked) open(asked); Window.renderTop(); }
  const line = () => offer ? btn(html`${icon('arrow')}${t('workbench.shown.offer', {name: offer.name})}`, 'shown-offer', '', 'text-btn') : '';
  return {hear, says, heard, press, line};
})();

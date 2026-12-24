// How much a place says as it opens, and a card as it is pressed: the visible characters inside the sheet, a Chinese
// page's by character and an English one's by word. Company names, a picture's axis and its spans are not
// counted, nor a notice: a question's words are the Host's, and say all that a yes allows.
const LIMITS = {overview: {zh: 40, en: 25}, evidence: {zh: 70, en: 35}, requests: {zh: 80, en: 45}, // the sheet around its cards
  closed: {zh: 30, en: 18}, card: {zh: 80, en: 45}, strategy: {zh: 90, en: 45}, watch: {zh: 120, en: 60}}; // a strategy's card before it is pressed, a card, a strategy's, and six companies each with its risk
const LEFT_OUT = ['page-name', 'page-axis', 'ui-segments', 'sr-only', 'banner'];
const VOID = new Set(['br', 'hr', 'img', 'input', 'link', 'meta', 'path', 'wbr']);

/* The words of a markup in order, each with the class of the card it stands in; what is left out, hidden or drawn is skipped. */
function words(markup) {
  const said = [], open = [];
  for (const [, shut, tag, attrs = '', text] of markup.matchAll(/<(\/?)([a-zA-Z][\w-]*)((?:"[^"]*"|'[^']*'|[^>"'])*)>|([^<]+)/g)) {
    if (text !== undefined) { if (text.trim() && !open.some((x) => x.skip)) said.push({text: text.trim(), card: open.findLast((x) => x.card)?.card || ''}); continue; }
    if (shut) { if (!VOID.has(tag)) while (open.length && open.pop().tag !== tag); continue; } // a browser closes what the page's own markup leaves open
    if (VOID.has(tag) || attrs.endsWith('/')) continue;
    const classes = /\sclass="([^"]*)"/.exec(attrs)?.[1].split(/\s+/) || [];
    open.push({tag, card: classes.includes('page-card') ? /\sdata-card="([^"]*)"/.exec(attrs)?.[1] + (classes.includes('is-strategy') ? tag === 'button' ? ' closed' : ' strategy' : ' card') : '', skip: ['template', 'svg', 'script'].includes(tag) || /\shidden(?=[\s=]|$)/.test(attrs) || classes.some((name) => LEFT_OUT.includes(name))});
  }
  return said;
}
const plain = (text) => text.replace(/&(amp|lt|gt|quot|#39);/g, (_, name) => ({amp: '&', lt: '<', gt: '>', quot: '"', '#39': "'"})[name]);
const count = (text, language) => (language === 'zh' ? [...text.replace(/\s/g, '')].length : text.split(/\s+/).filter((word) => /[\p{L}\p{N}]/u.test(word)).length);
/* What stands over its limit on a page: the sheet itself, and each card by its own. */
function over(markup, page, language) {
  const parts = new Map([['', []]]);
  for (const {text, card} of words(markup)) parts.set(card, [...(parts.get(card) || []), plain(text)]);
  return [...parts].flatMap(([card, all]) => {
    const said = all.join(' '), limit = LIMITS[card === 'watch card' ? 'watch' : card ? card.split(' ').at(-1) : page]?.[language], n = count(said, language);
    return limit && n > limit ? [`${card || page} says ${n} of ${limit}: ${said.slice(0, 160)}`] : [];
  });
}

module.exports = {over};

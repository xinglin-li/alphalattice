// What a page tells its Host of itself, and what it does when it is asked to show something: the real modules, on a clock the
// harness turns. The Host's own table of pages and keys (`shown_pages`) is held to the page's grammar here.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const library = require('./workbench_library.cjs');
const appDir = process.argv[2], host = JSON.parse(process.argv[3]).shown_pages;
const finish = library.guard('workbench_shown');
const WORK = [8, 4, 4, 4, 12].map((n) => '1'.repeat(n)).join('-');

function page(hash = '#page=overview') {
  let now = 1_000_000;
  class Clock extends Date { static now() { return now; } }
  const heard = {}, went = [], c = {
    console, URLSearchParams, Number, Math, Set, Map, Object, Array, String, JSON, Boolean, Uint8Array, Date: Clock, crypto: globalThis.crypto,
    location: {hash}, history: {state: null}, document: {hidden: false, querySelector: (what) => (what === '[data-action="question-answer"]' && c.question ? {} : null)}, app: {page: 'overview', inputs: []}, busy: false, standing: '', tops: 0,
    html: String.raw, icon: () => '', btn: (words, action) => `<${action}>${words}`, t: (key, slots) => key + ':' + (slots?.name || ''),
  };
  Object.assign(c, {LiveActivity: {busy: () => c.busy}, LiveStrategies: {standing: () => c.standing}, Window: {renderTop: () => { c.tops++; }}});
  library.context(c, appDir);
  const read = (name) => fs.readFileSync(path.join(appDir, name), 'utf8'), router = read('router.js'), state = read('state.js'), dock = read('window.js');
  const cut = (text, from, to) => text.slice(text.indexOf(from), text.indexOf(to, text.indexOf(from)));
  vm.runInContext(read('tools.js') + cut(state, 'const ROUTES = {', '/* Routes a reader') + 'for (const {id, after, word} of TOOL_PAGES) ROUTES[id] = [ROUTES[after][0], word];'
    + cut(dock, 'const DOCK_WORDS = {', 'for (const {id, after') + 'for (const {id, word} of TOOL_PAGES) DOCK_WORDS[id] = word;' + cut(dock, 'const pageWord', '/* The page in view')
    + cut(router, 'const hashParams', '/* Rewrite') + cut(router, 'const REVIEW_OBJECT', '/* The id of the object')
    + read('shown.js') + ';globalThis.W={Shown,ROUTES,OBJECT_KEYS,SHOWN_KEYS,dockWord,shownAddress,readingAddress};', c, {filename: 'shown'});
  c.navigate = (name, keys) => { went.push([name, {...keys}]); };
  c.W.Shown.hear({addEventListener: (kind, run) => { heard[kind] = run; }});
  return {c, went, S: c.W.Shown, said: () => Object.fromEntries(new URLSearchParams(c.W.Shown.says())), pass: (ms) => { now += ms; }, touch: (isTrusted = true) => heard.keydown({isTrusted})};
}

function theHostKnowsEveryPageAndKey() {
  const {W} = page().c, pages = Object.keys(W.ROUTES).filter((id) => id !== 'kit');
  assert.deepEqual(Object.keys(host.pages).sort(), [...pages].sort(), 'the Host reads exactly the pages there are');
  for (const id of pages) assert.equal(host.pages[id], W.dockWord(id), `${id} is told by the name its reader sees`);
  assert.deepEqual([...W.SHOWN_KEYS].sort(), [...host.keys].sort(), 'the page says the keys the Host reads, and no other');
}
function itSaysItsAddressAndNothingTyped() {
  const w = page(`#page=requests&card=${WORK}&step=s1&q=my+secret&lang=zh&theme=dark&kind=all&row=x&follow=latest`), first = w.said();
  assert.match(first.id, /^[\da-f]{32}$/);
  assert.equal(first.at, `page=requests&card=${WORK}&step=s1`, 'no search, no language, no ground and no following');
  assert.ok(!('hidden' in first) && !('idle' in first), 'nobody has touched it yet');
  w.touch(false); assert.ok(!('idle' in w.said()), 'a script is not its reader');
  w.touch(); w.pass(4000); w.c.document.hidden = true;
  assert.deepEqual([w.said().idle, w.said().hidden, w.said().id], ['4', '1', first.id]);
  assert.notEqual(page().said().id, first.id, 'another load is another page');
  w.c.location.hash = '#page=strategies&strategy=a'; const held = w.c.W.readingAddress(); w.c.location.hash = '#page=strategies&strategy=a&card=held:NVDA';
  w.c.standing = 'a'; assert.equal(w.said().at, 'page=strategies&strategy=a&card=held%3ANVDA');
  w.c.location.hash = '#page=strategies&card=held:NVDA'; assert.equal(w.said().at, 'page=strategies&strategy=a&card=held%3ANVDA', 'the strategy it shows where its address names none');
  w.c.location.hash = '#page=strategies&strategy=b'; assert.equal(w.said().at, 'page=strategies&strategy=b', 'never another than the one its address names');
  assert.equal(w.c.W.readingAddress(), held, 'what opens over a page ends no read of it');
  for (const publication of ['blake3:' + 'a'.repeat(64), 'blake3:' + 'b'.repeat(64)]) {
    w.c.location.hash = '#' + new URLSearchParams({page: 'portfolio', forward_update: WORK, update_publication_hash: publication});
    const address = new URLSearchParams(w.said().at);
    assert.deepEqual([address.get('forward_update'), address.get('update_publication_hash')], [WORK, publication]);
  }
}
/* The lab opened by the product's own link from a curation, whose draft names a receipt, an input and its binding. */
function aDraftsSourceStaysOnThePage() {
  const w = page(), text = fs.readFileSync(path.join(appDir, 'components.js'), 'utf8'), from = text.indexOf('function prerequisiteWays('), ways = [];
  w.c.link = (_words, name, _look, keys) => { ways.push(new URLSearchParams({page: name, ...keys})); return ''; };
  vm.runInContext(text.slice(from, text.indexOf('\n}\n', from) + 2) + ';globalThis.waysOf=prerequisiteWays;', w.c);
  w.c.waysOf({handoff: {operation: 'EXPERIMENT_HANDOFF_PREVIEW', task_id: WORK, curation_receipt_hash: 'receipt'}}, {id: 'input', binding: 'binding'});
  assert.ok(ways[0].get('draft_source').includes('receipt'), 'the link carries the draft');
  for (const key of ['research_input', 'input_binding', 'plan', 'origin']) ways[0].set(key, 'x');
  w.c.location.hash = '#' + ways[0]; assert.equal(w.said().at, 'page=lab', 'and the Host is told the page alone');
}
function whatIsAskedOpensOrIsOffered() {
  const asked = {id: 'a1', name: 'Which factors', address: {page: 'requests', card: WORK}}, w = page();
  w.said(); w.S.heard(undefined); assert.equal(w.went.length, 0);
  w.S.heard(asked); assert.deepEqual(w.went, [['requests', {card: WORK}]]);
  assert.equal(w.said().opened, 'a1'); assert.equal(w.said().opened, 'a1', 'said again until a read of it is answered');
  w.S.heard(undefined); assert.ok(!('opened' in w.said()));
  w.S.heard(asked); assert.equal(w.went.length, 1, 'an ask that comes again is taken once');
  w.c.busy = true; w.S.heard({...asked, id: 'a2'});
  assert.equal(w.went.length, 1, 'a reader who writes is not moved'); assert.ok(String(w.S.line()).includes('Which factors')); assert.equal(w.said().offered, 'a2');
  w.S.press(); assert.equal(w.went.length, 2); assert.equal(String(w.S.line()), ''); w.S.press(); assert.equal(w.went.length, 2, 'once');
  w.c.busy = false; w.c.question = true; w.S.heard({...asked, id: 'a4'}); assert.equal(w.went.length, 2, 'a question in view is not walked away from'); assert.equal(w.said().offered, 'a4'); w.c.question = false;
  w.c.busy = false; w.S.heard({id: 'a3', name: 'x', address: {page: 'nowhere'}}); assert.equal(w.went.length, 2, 'no page of ours is not opened');
}

theHostKnowsEveryPageAndKey();
itSaysItsAddressAndNothingTyped();
aDraftsSourceStaysOnThePage();
whatIsAskedOpensOrIsOffered();
finish();

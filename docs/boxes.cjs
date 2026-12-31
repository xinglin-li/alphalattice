// Reads every page of the built documents at a phone's widths and names the words that stand outside their box:
//   node docs/boxes.cjs <output>/site
// A box is a control or a cell with an edge or a ground of its own; the row above a title holds one line. No page is
// wider than its screen, and every formula is drawn and fits a common phone whole.
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');

const TOOL = path.join(__dirname, '..', 'third_party', 'playwright'); // `./scripts/playwright.ps1 setup` installs it
process.env.PLAYWRIGHT_BROWSERS_PATH ??= path.join(TOOL, '.browsers');
const {chromium} = require(path.join(TOOL, 'node_modules', 'playwright-core'));

const WIDTHS = [390, 320];
const ROW = 40; // pixels: one line of the row above the title
const TYPES = {'.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml', '.woff2': 'font/woff2', '.webp': 'image/webp', '.png': 'image/png'};
const site = path.resolve(process.argv[2] || '.');

const serve = http.createServer((request, response) => {
  let file = path.join(site, decodeURIComponent(new URL(request.url, 'http://site').pathname));
  if (file.endsWith(path.sep)) file = path.join(file, 'index.html');
  if (!(file + path.sep).startsWith(site + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return response.writeHead(404).end();
  response.writeHead(200, {'content-type': TYPES[path.extname(file)] || 'application/octet-stream'});
  fs.createReadStream(file).pipe(response);
});

const pages = fs.readdirSync(site, {recursive: true, withFileTypes: true})
  .filter((one) => one.name === 'index.html')
  .map((one) => path.relative(site, one.parentPath).split(path.sep).join('/')).sort();

function outside([row, common]) {
  const found = [];
  for (const one of document.querySelectorAll('button,a,kbd,code,.crumb,th,td,summary,span')) {
    const style = getComputedStyle(one);
    if (one.offsetParent === null || style.display === 'inline' || !one.innerText) continue;
    const boxed = style.borderTopWidth !== '0px' || style.backgroundColor !== 'rgba(0, 0, 0, 0)' || one.parentElement.matches('.pagecopy');
    if (!boxed || ['auto', 'scroll'].includes(style.overflowX)) continue;
    if (one.scrollHeight > one.clientHeight + 3 || one.scrollWidth > one.clientWidth + 2) found.push(one.innerText.slice(0, 40).replace(/\s+/g, ' '));
  }
  const line = document.querySelector('.ln');
  if (line && line.getBoundingClientRect().height > row) found.push(`the row above the title: ${line.innerText.replace(/\s+/g, ' ')}`);
  for (const one of document.querySelectorAll('.katex-error,.tex:not(:has(.katex))')) found.push(`a formula is not drawn: ${one.textContent.slice(0, 60)}`);
  if (innerWidth === common) for (const one of document.querySelectorAll('div.tex')) if (one.scrollWidth > one.clientWidth + 2) found.push(`a formula is ${one.scrollWidth - one.clientWidth} pixels wider than its page`);
  if (document.documentElement.scrollWidth > innerWidth) found.push(`the page is ${document.documentElement.scrollWidth - innerWidth} pixels wider than the screen`);
  return found;
}

(async () => {
  if (!pages.length) throw new Error(`${site} holds no page; name the site folder of a build`);
  await new Promise((resolve) => serve.listen(0, '127.0.0.1', resolve));
  const root = `http://127.0.0.1:${serve.address().port}/`;
  const browser = await chromium.launch({headless: true, executablePath: process.env.QA_CHROME || undefined});
  const left = WIDTHS.flatMap((width) => pages.map((page) => [width, page]));
  const faults = [];
  await Promise.all(Array.from({length: 6}, async () => {
    const page = await browser.newPage({reducedMotion: 'reduce'});
    for (let one; (one = left.shift());) {
      await page.setViewportSize({width: one[0], height: 812});
      const answer = await page.goto(root + one[1] + (one[1] && '/'), {waitUntil: 'load'});
      if (answer.status() !== 200) throw new Error(`${one[1]} answered ${answer.status()}`);
      await page.evaluate(() => document.fonts.ready);
      const words = await page.evaluate(outside, [ROW, WIDTHS[0]]);
      if (words.length) faults.push(`${one[1] || '.'} at ${one[0]}: ${words.join(' | ')}`);
    }
  }));
  await browser.close();
  serve.close();
  if (faults.length) throw new Error(`words stand outside their box:\n${faults.sort().join('\n')}`);
  console.log(`${pages.length} pages at ${WIDTHS.join(' and ')} pixels: every word inside its box, every formula drawn`);
})().catch((error) => { console.error(error.message); process.exit(1); });

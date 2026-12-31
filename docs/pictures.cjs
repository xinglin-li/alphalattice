// Takes the documents' pictures from the public example, in both languages, both themes and two widths:
//   alphalattice demo --port 8791 --no-browser
//   node docs/pictures.cjs http://127.0.0.1:8791 [name ...]
// Each picture is one place of the Workbench: its address, the part whose width it shows, and where it begins and
// ends. A phone gets the page as a phone shows it, never a wide one shrunk.
const fs = require('node:fs');
const path = require('node:path');

const TOOL = path.join(__dirname, '..', 'third_party', 'playwright'); // `./scripts/playwright.ps1 setup` installs it
process.env.PLAYWRIGHT_BROWSERS_PATH ??= path.join(TOOL, '.browsers');
const {chromium} = require(path.join(TOOL, 'node_modules', 'playwright-core'));

const TITLE = {en: "Do the past year's biggest winners", zh: '八种一年动量选股规则'}; // how the first study's title begins
const YEARS = '.page-card:is(:has-text("By year"), :has-text("分年度"))';
const LED = '.panel-main .part-holds .card-led'; // the lead over the years, above its curve
const LINED = '.page-card.is-lined';
const PICTURES = {
  'first-study-report': {
    at: (study) => `page=requests&card=${study}`,
    wide: {width: 1240, of: '.panel-main', top: '.panel-main .is-answer', bottom: ['.panel-main .page-strip']},
    phone: {width: 430, of: '.panel-main', top: '.panel-main .is-answer', bottom: ['.panel-main .page-strip']},
  },
  'first-study-curve': {
    at: (study) => `page=requests&card=${study}`,
    wide: {width: 1240, of: '.panel-main', top: LED, bottom: ['.panel-main .page-picture']},
    phone: {width: 430, of: '.panel-main', top: LED, bottom: ['.panel-main .page-picture']},
  },
  'first-study-steps': {
    at: (study) => `page=requests&card=${study}&part=steps`,
    press: {en: '.step-row [data-action=step-fold][aria-expanded=false] >> nth=0'}, // the backtests, folded there
    wide: {width: 1240, of: '.steps', top: '[role=tablist]', bottom: ['.steps-tree .step-row >> nth=-1', '.step-body .step-part >> nth=-1']},
    phone: {width: 430, of: '.steps-side', top: '[role=tablist]', bottom: ['.steps-tree .step-row >> nth=7'] /* the list scrolls below it */},
  },
  'research-years': {
    at: (study) => `page=requests&card=${study}`, // its best test is pressed there
    press: {en: 'text=Winners fully invested', zh: 'text=取消缓冲区'},
    wide: {width: 1440, of: YEARS, top: YEARS, bottom: [YEARS]},
    phone: {width: 430, of: YEARS, top: YEARS, bottom: [YEARS]},
  },
  'research-tries': {
    at: (study) => `page=requests&card=${study}&part=tries`,
    wide: {width: 1240, of: '.panel-section', top: '.panel-section', bottom: ['.panel-section >> nth=-1']},
    phone: {width: 430, of: '.panel-section', top: '.panel-section', bottom: ['.panel-section >> nth=-1']},
  },
  'research-factors': {
    at: () => 'page=factor',
    wide: {width: 1240, of: '.page-card >> nth=0', top: '.page-card >> nth=0', bottom: ['.page-card >> nth=0']},
    phone: {width: 430, of: '.page-card >> nth=0', top: '.page-card >> nth=0', bottom: ['.page-card >> nth=0']},
  },
  steps: { // the wide ones of these three show the whole page, as the README does
    at: (study) => `page=requests&card=${study}&part=steps`,
    press: {en: '.step-row [data-action=step-fold][aria-expanded=false] >> nth=0'},
    phone: {width: 430, of: '.steps-side', top: '[role=tablist]', bottom: ['.steps-tree .step-row >> nth=7']},
  },
  strategies: {
    at: () => 'page=strategies',
    phone: {width: 430, of: LINED, top: LINED, bottom: [LINED]},
  },
  risk: {
    at: () => 'page=risk-analysis',
    phone: {width: 430, of: LINED, top: LINED, bottom: [`${LINED} >> nth=1`]},
  },
  'first-study-review': {
    at: () => 'page=evaluation',
    press: {en: `text=${TITLE.en}`, zh: `text=${TITLE.zh}`},
    wide: {width: 1440, edge: 0, of: '.reader-one', top: '.reader-one', bottom: ['.reader-one .page-strip']},
    phone: {width: 430, of: '.reader-one .panel-about', top: '.reader-one .panel-about .panel-group', bottom: ['.reader-one .panel-about .panel-group']},
  },
};
const EDGE = 16; // of the page's own ground around what is shown
const LANG = {en: 'en', zh: 'zh-CN'};

(async () => {
  const [site, ...names] = process.argv.slice(2);
  const browser = await chromium.launch({headless: true, executablePath: process.env.QA_CHROME || undefined});
  const wanted = Object.entries(PICTURES).filter(([name]) => !names.length || names.includes(name));
  const open = async (at, language, options) => {
    const page = await browser.newPage({viewport: {width: 1440, height: 2600}, deviceScaleFactor: 2, ...options});
    await page.goto(`${site}/#${at}&lang=${LANG[language]}`, {waitUntil: 'networkidle'});
    await page.waitForTimeout(900);
    return page;
  };
  const press = async (page, place) => { await page.locator(place).filter({visible: true}).first().click(); await page.mouse.move(0, 0); await page.waitForTimeout(900); };

  const take = async (language, theme) => {
    const list = await open('page=requests', language);
    await press(list, `text=${TITLE[language]}`);
    const study = new URLSearchParams(new URL(list.url()).hash.slice(1)).get('card');
    await list.close();
    for (const [name, one] of wanted) for (const kind of ['wide', 'phone'].filter((kind) => one[kind])) {
      const shown = one[kind];
      const page = await open(one.at(study), language, {viewport: {width: shown.width, height: 2600}, colorScheme: theme});
      if (one.press?.[language]) await press(page, one.press[language]);
      const boxOf = async (place) => {
        const box = await page.locator(place).filter({visible: true}).first().boundingBox({timeout: 5000}).catch(() => null);
        if (!box) throw new Error(`${language}/${name} (${kind}): nothing stands at ${place}`);
        return box;
      };
      const [of, top] = [await boxOf(shown.of), await boxOf(shown.top)];
      let bottom = 0;
      for (const place of shown.bottom) { const box = await boxOf(place); bottom = Math.max(bottom, box.y + box.height); }
      const edge = shown.edge ?? EDGE;
      const clip = {x: of.x - edge, y: top.y - edge, width: of.width + 2 * edge, height: bottom - top.y + edge + EDGE};
      const png = await page.screenshot({clip, animations: 'disabled'});
      const webp = await page.evaluate(async (data) => {
        const image = new Image(); image.src = 'data:image/png;base64,' + data; await image.decode();
        const canvas = Object.assign(document.createElement('canvas'), {width: image.width, height: image.height});
        canvas.getContext('2d').drawImage(image, 0, 0);
        return canvas.toDataURL('image/webp', 0.9).split(',')[1];
      }, png.toString('base64'));
      const file = `${name}${kind === 'phone' ? '-phone' : ''}-${theme}.webp`;
      fs.writeFileSync(path.join(__dirname, 'site', 'prose', language, 'assets', file), Buffer.from(webp, 'base64'));
      console.log(language, file, Math.round(clip.width) + 'x' + Math.round(clip.height), Math.round(webp.length * 0.75 / 1024) + ' KB');
      await page.close();
    }
  };
  await Promise.all(['en', 'zh'].flatMap((language) => ['dark', 'light'].map((theme) => take(language, theme))));
  await browser.close();
})().catch((error) => { console.error(error.message); process.exit(1); });

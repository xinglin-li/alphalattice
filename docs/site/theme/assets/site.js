const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)],zh=document.body.dataset.zh==='1',t=(a,b)=>zh?a:b,base=document.body.dataset.base.replace(/\/?$/,'/');
const paths={sun:'M12 4V2m0 20v-2M4 12H2m20 0h-2M6.3 6.3 4.9 4.9m14.2 14.2-1.4-1.4m0-11.4 1.4-1.4M4.9 19.1l1.4-1.4M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',moon:'M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z',copy:'M9 9h11v11H9zM5 15H4V4h11v1',check:'m5 12.5 4.5 4.5L19 7.5',before:'m14.5 6-6 6 6 6',chev:'m9.5 6 6 6-6 6',book:'M4 5.5c3-1 5.5-1 8 .7 2.500-1.700 5-1.700 8-.7V19c-3-1-5.500-1-8 .7-2.500-1.700-5-1.700-8-.7Z'};
const ic=(k,w=16)=>`<svg aria-hidden="true" width="${w}" height="${w}" viewBox="0 0 24 24" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.65" stroke="currentColor" fill="none"><path d="${paths[k]}"/></svg>`;
const root=document.documentElement,mode=()=>{$('#theme').innerHTML=ic(root.classList.contains('light')?'moon':'sun',17)};mode();
$('#theme').onclick=()=>{const l=root.classList.toggle('light');try{localStorage.setItem('al.docs.mode',l?'light':'dark')}catch{}mode();$$('.graph').forEach(g=>g.redraw?.())};
const language = $('#language');
language.addEventListener('click', () => {
  language.hash = location.hash;
});
const menu=on=>{document.body.classList.toggle('showmenu',on);$('#hamb').setAttribute('aria-expanded',on)};$('#hamb').onclick=()=>menu(!document.body.classList.contains('showmenu'));$('#navmask').onclick=()=>menu(false);
document.querySelectorAll('.tex').forEach(e=>katex.render(e.textContent,e,{displayMode:e.tagName==='DIV',throwOnError:false,macros:{'\\one':'\\htmlClass{one}{#1}','\\two':'\\htmlClass{two}{#1}'},trust:c=>c.command==='\\htmlClass',strict:c=>c==='htmlExtension'?'ignore':'warn'}));
/* The page as Markdown: fetched before the press ends, so the copy is made in the same gesture. */
const more=$('.pagecopy .more'),box=$('.pagecopy .menu'),open=on=>{box.hidden=!on;more.setAttribute('aria-expanded',on)};let md;
const page=()=>md??=fetch($('#copyMd').dataset.md).then(r=>r.text());$('.pagecopy').onpointerenter=page;
async function copyPage(){const b=$('#copyMd'),was=b.innerHTML;await navigator.clipboard.writeText(await page());b.innerHTML=ic('check')+`<span class="copyword">${t('已复制','Copied')}</span>`;open(false);setTimeout(()=>b.innerHTML=was,1500)}
$('#copyMd').onclick=copyPage;$('[data-copy-page]').onclick=copyPage;more.onclick=()=>open(box.hidden);document.addEventListener('click',e=>{if(!e.target.closest('.pagecopy'))open(false)});
$$('.highlight').forEach(h=>{if(h.classList.contains('language-text'))return;const b=document.createElement('button');b.className='action copy';b.setAttribute('aria-label',t('复制代码','Copy code'));b.innerHTML=ic('copy',15);b.onclick=async()=>{await navigator.clipboard.writeText(h.querySelector('pre').innerText.trimEnd());b.innerHTML=ic('check',15);setTimeout(()=>b.innerHTML=ic('copy',15),1400)};h.append(b)});
/* A chart is drawn from the table that stands in the page's own Markdown. */
$$('figure[data-chart=trials]').forEach(f=>{const rows=[...f.querySelectorAll('tbody tr')].map(r=>[...r.cells].map(c=>c.innerText.trim()));let i=rows.reduce((a,r,k)=>+r[1]>+rows[a][1]?k:a,0),all=true;const low=Math.min(0,Math.floor(Math.min(...rows.map(r=>+r[1]))));const cap=f.querySelector('figcaption').innerText;
f.insertAdjacentHTML('afterbegin',`<div class="card-top"><figcaption>${cap}</figcaption><div class="segs" role="group"><button data-all aria-pressed="true">${t('统一复核','All eight')}</button><button data-then aria-pressed="false">${t('检验当时','At each test')}</button></div></div><svg class="graph" role="slider" tabindex="0" aria-label="${t('选择版本，左右键切换','Select a version with the arrow keys')}" aria-valuemin="1" aria-valuemax="${rows.length}"></svg><div class="gfoot"><output aria-live="polite"></output><div class="steps"><button data-prev aria-label="${t('上一个版本','Previous version')}">${ic('before')}</button><button data-next aria-label="${t('下一个版本','Next version')}">${ic('chev')}</button></div></div>`);
f.querySelectorAll('figcaption')[1].remove();const g=f.querySelector('.graph'),n=rows.length,q=s=>f.querySelector(s);
const draw=g.redraw=()=>{const w=g.clientWidth,H=g.clientHeight,b=H-30,edge=34,end=w,step=(end-edge)/n;if(w<150)return;const x=k=>edge+step*(k+.5),y=v=>b-(v-low)*(b-22)/(3-low),bar=k=>+rows[k][all?3:2],label=(a,c,s,cl='',an='middle')=>`<text class="${cl}" x="${a}" y="${c}" text-anchor="${an}">${s}</text>`,wide=Math.min(54,step*.52);let s='',said='';
for(let j=low;j<4;j++)s+=`<path d="M${edge} ${y(j)}H${end}" stroke="var(--line)"/>`+label(0,y(j)+4,String(j).replace('-','\u2212'),'','start');
rows.forEach((r,k)=>{const v=+r[1],on=k===i,X=x(k)-wide/2,Y=y(v);s+=(v<0?`<path d="M${X} ${y(0)}V${Y-4}q0 4 4 4h${wide-8}q4 0 4-4V${y(0)}z" fill="${on?'var(--mint)':'var(--mintsoft)'}"/>`:`<path d="M${X} ${y(0)}V${Math.min(Y+4,y(0))}q0-4 4-4h${wide-8}q4 0 4 4V${y(0)}z" fill="${on?'var(--mint)':'var(--mintsoft)'}"/>`);said+=label(x(k),v<0?Y+17:Y-9,v.toFixed(2).replace('-','\u2212'),on?'label':'')+label(x(k),b+22,k+1,on?'label':'');if(!all)s+=`<path d="M${x(k)-step/2+3} ${y(bar(k))}H${x(k)+step/2-3}" stroke="var(--ink)" stroke-width="1.6"/>`});
if(all)s+=`<path d="M${edge} ${y(bar(n-1))}H${end}" stroke="var(--ink)" stroke-width="1.6" stroke-dasharray="6 5"/>`+label(end,y(bar(n-1))-9,t('临界值 ','Threshold ')+bar(n-1).toFixed(2),'label','end');
g.innerHTML=s+said;g.setAttribute('viewBox',`0 0 ${w} ${H}`);g.setAttribute('aria-valuenow',i+1);g.setAttribute('aria-valuetext',rows[i][0]+' '+rows[i][1]+' / '+bar(i));q('output').innerHTML=`<strong>${i+1} / ${n}　${rows[i][0]}</strong>　${+rows[i][1]>bar(i)?t('高于临界值','Above the threshold'):t('低于临界值','Below the threshold')}`;q('[data-prev]').disabled=!i;q('[data-next]').disabled=i===n-1;q('[data-all]').setAttribute('aria-pressed',all);q('[data-then]').setAttribute('aria-pressed',!all)};
const step=k=>{i=Math.max(0,Math.min(n-1,k));draw()};q('[data-all]').onclick=()=>{all=true;draw()};q('[data-then]').onclick=()=>{all=false;draw()};q('[data-prev]').onclick=()=>step(i-1);q('[data-next]').onclick=()=>step(i+1);
const pick=e=>step(Math.round((n-1)*((e.clientX-g.getBoundingClientRect().left-34)/(g.clientWidth-34)-.5/n)*n/(n-1)));g.onpointerdown=e=>{g.setPointerCapture(e.pointerId);pick(e)};g.onpointermove=e=>{if(g.hasPointerCapture(e.pointerId))pick(e)};g.onkeydown=e=>{const m={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:n-1};if(e.key in m){e.preventDefault();step(m[e.key])}};new ResizeObserver(draw).observe(g);draw()});
/* On a phone, a table whose names break over three lines sets each name on a line and its text under it. The glossary does in every language. */
const tables = $$('main table').filter(t => !t.closest('.interactive,.reference-index'));
const lines = c => { const words = document.createRange(); words.selectNodeContents(c); return words.getBoundingClientRect().height / parseFloat(getComputedStyle(c).lineHeight); };
const stack = () => tables.forEach((t, k) => {
  t.classList.remove('stacked');
  t.classList.toggle('again', !!k && !!t.tHead && t.tHead.innerHTML === tables[k - 1].tHead?.innerHTML);
  if (innerWidth > 600) return;
  const rows = [...t.tBodies[0].rows], heads = [...t.querySelectorAll('thead th')].map(h => h.innerText);
  const narrow = t.closest('.glossary') || rows.some(r => lines(r.cells[0]) > 2.5 || [...r.cells].some(c => lines(c) > 4.5));
  if (!narrow || rows.some(r => [...r.cells].slice(1).some(c => getComputedStyle(c).textAlign === 'right'))) return;
  if (heads.length > 2) rows.forEach(r => [...r.cells].forEach((c, k) => k > 1 && (c.dataset.head = heads[k])));
  t.classList.add('stacked');
});
addEventListener('resize', stack); document.fonts.ready.then(stack);
/* Groups side by side: the first and the last are the ones compared. */
$$('figure[data-chart=groups]').forEach(f => {
  const rows = [...f.querySelectorAll('tbody tr')].map(r => [...r.cells].map(c => c.innerText.trim())), n = rows.length;
  const told = f.querySelector('figcaption'), top = Math.max(...rows.map(r => parseFloat(r[1]))) * 1.15;
  f.insertAdjacentHTML('afterbegin', `<div class="card-top"></div><svg class="graph" role="img" aria-label="${rows.map(r => r.join(' ')).join('; ')}"></svg><div class="gfoot"><output>${rows[0][0]} · ${rows[n - 1][0]}</output></div>`);
  f.querySelector('.card-top').append(told);
  const g = f.querySelector('.graph');
  const text = (x, y, words, on, at = 'middle') => `<text class="${on ? 'label' : ''}" x="${x}" y="${y}" text-anchor="${at}">${words}</text>`;
  const draw = g.redraw = () => {
    const w = g.clientWidth, h = g.clientHeight, floor = h - 30, edge = 40, step = (w - edge) / n, wide = Math.min(54, step * .62);
    if (w < 150) return;
    const y = v => floor - v / top * (floor - 22);
    let s = '';
    for (let v = 0; v < top; v += .5) s += `<path d="M${edge} ${y(v)}H${w}" stroke="var(--line)"/>` + text(0, y(v) + 4, v.toFixed(1) + '%', false, 'start');
    rows.forEach((r, k) => {
      const x = edge + step * (k + .5), on = !k || k === n - 1, v = parseFloat(r[1]);
      s += `<path d="M${x - wide / 2} ${floor}V${y(v) + 4}q0-4 4-4h${wide - 8}q4 0 4 4V${floor}z" fill="${on ? 'var(--mint)' : 'var(--mintsoft)'}"/>` + text(x, y(v) - 9, step < 40 ? v.toFixed(1) : r[1], on) + text(x, floor + 22, k + 1, on);
    });
    g.innerHTML = s; g.setAttribute('viewBox', `0 0 ${w} ${h}`);
  };
  new ResizeObserver(draw).observe(g); draw();
});
const sync=()=>{const hs=$$('main h2');if(!hs.length)return;let el=hs.filter(x=>x.getBoundingClientRect().top<=125).pop()||hs[0];if(innerHeight+scrollY>=root.scrollHeight-2)el=hs.at(-1);$$('.side>a').forEach(a=>a.classList.toggle('current',a.hash==='#'+encodeURI(el.id)||a.hash==='#'+el.id))};addEventListener('scroll',sync,{passive:true});sync();
/* The search index holds the page text. Reference records supply the reader's questions. */
const dialog = $('#dialog'), q = $('#q'), list = $('#results');
const flat = text => text.normalize('NFKD').replace(/[\p{M}\p{P}\s]/gu, '').toLowerCase();
const esc = text => text.replace(/&/g, '&amp;').replace(/</g, '&lt;');
let index, found = [], at = 0;
const load = () => index ??= Promise.all([
  fetch(base + 'search/search_index.json').then(response => response.json()),
  fetch(base + 'search/reference.json').then(response => response.json()),
]).then(([{docs}, reference]) => {
  const titles = Object.fromEntries(docs.filter(doc => !doc.location.includes('#')).map(doc => [doc.location, doc.title]));
  return docs.flatMap(doc => {
    const [path, fragment] = doc.location.split('#');
    const record = reference[path];
    if (fragment && record) return [];
    return [{
      ...doc,
      subtitle: record?.question ?? (fragment ? titles[path] : ''),
      reference: Boolean(record),
      terms: [doc.title, ...(record?.terms ?? [])].map(flat),
      text: flat(doc.text),
      root: !fragment,
    }];
  });
});
function hi(position) {
  at = position;
  $$('.res').forEach((row, number) => row.classList.toggle('hi', number === position));
  $$('.res')[position]?.scrollIntoView({block: 'nearest'});
}
function relevance(doc, query) {
  if (doc.terms.some(term => term === query)) return 3;
  if (doc.terms.some(term => term.includes(query))) return 2;
  return Number(doc.text.includes(query));
}
async function suggest() {
  const all = await load();
  const query = flat(q.value.trim());
  found = (query
    ? all.map(doc => ({doc, score: relevance(doc, query)})).filter(match => match.score)
      .sort((left, right) => right.score - left.score).map(match => match.doc)
    : all.filter(doc => doc.root)).slice(0, 24);
  list.innerHTML = found.length
    ? found.map(doc => `<a class="res${doc.reference ? ' reference-result' : ''}" href="${base + doc.location}">${ic('book')}<span>${esc(doc.title)}</span><small>${esc(doc.subtitle)}</small></a>`).join('')
    : `<p>${t('没有找到。可改用方法名、字段或命令检索。','Nothing found. Try a method, a field or a command.')}</p>`;
  hi(0);
}
const find=()=>{if(dialog.open)return;dialog.showModal();q.value='';suggest();q.focus()};$('#searchBtn').onclick=find;$('#exit').onclick=()=>dialog.close();q.oninput=suggest;dialog.onclick=e=>{if(e.target===dialog||e.target.closest('a'))dialog.close()};
q.onkeydown=e=>{if(!found.length)return;if(e.key==='Enter'){e.preventDefault();$$('.res')[at].click()}if(['ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();hi((at+found.length+(e.key==='ArrowDown'?1:-1))%found.length)}};
document.addEventListener('keydown',e=>{if(e.key==='Escape'){menu(false);open(false)}if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'||e.key==='/'&&!/INPUT|TEXTAREA/.test(e.target.tagName)){e.preventDefault();find()}});
/* The product's film runs while it is seen, and stands still for a reader who asks for less motion. A press stops it. */
$$('.shotbox video').forEach(video => {
  if (matchMedia('(prefers-reduced-motion:reduce)').matches) return;
  const source = video.querySelector('source');
  let stopped = false;
  video.onclick = () => {
    stopped = !video.paused;
    if (stopped) video.pause();
    else video.play().catch(() => {});
  };
  new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) {
      video.pause();
      return;
    }
    if (!source.src) {
      source.src = source.dataset.src;
      video.load();
    }
    if (!stopped) video.play().catch(() => {});
  }, {threshold: .25}).observe(video);
});
/* A step of a task that is pressed shows its words under the graph; without this they stand below it as a list. */
const tasks=$('.tasks');if(tasks){tasks.classList.add('pressing');const to=id=>{const one=document.getElementById(id);if(one?.classList.contains('task')){one.open=true;one.scrollIntoView({behavior:'smooth'});return true}};
tasks.addEventListener('click',e=>{const a=e.target.closest('a[href^="#"]');if(!a)return;const id=decodeURIComponent(a.getAttribute('href').slice(1));if(to(id)){e.preventDefault();history.replaceState(null,'','#'+id);return}const said=document.getElementById(id);if(!a.classList.contains('step')||!said)return;e.preventDefault();const task=a.closest('.task'),box=task.querySelector('.pressed'),on=a.classList.contains('on');task.querySelectorAll('.step.on').forEach(o=>o.classList.remove('on'));box.hidden=on;if(on)return;a.classList.add('on');box.innerHTML=said.innerHTML;box.append(document.querySelector('#kind-'+said.dataset.kind+' .offers').cloneNode(true));const opens=box.querySelector('.opens');if(opens)box.append(opens.closest('p'));box.scrollIntoView({block:'nearest',behavior:'smooth'})});
if(location.hash)to(decodeURIComponent(location.hash.slice(1)))}

/* Files you already have. Lastcopy looks in its own disks; for a disk of this computer the comparison happens here,
   in the browser: names and weights of the files are never sent. Only the archives you choose are. */
let asking = null;  // the button pressed on a withdrawn dataset, while the reason is read
let M = null, here = null, sending = null, asked = 0;
const JUNK = /(^|\/)(\.DS_Store|Thumbs\.db|desktop\.ini|\._[^/]*)$|(^|\/)\.pad\/|_____padding_file_/i;
const box = $('#mineBody'), picker = $('#mineFolder');
const copiesText = n => n ? pl(n, 'copy', 'copies') : T`No complete copies online: yours may be the last one`;
const mineRow = (name, below, acts, cls = '') => `<div class="field ${cls}"><div><h2>${name}</h2><p class="m">${below}</p></div><span class="mineActs">${acts}</span></div>`;
const mineButton = (what, value, text, cls = 'b') => `<button class="${cls}" data-${what}="${esc(value)}">${text}</button>`;
const part = (done, size) => Math.min(99, Math.floor(100 * done / size));

const mineActs = (f, acts) => asking?.id === f.id ? '' : acts;
const mineNotice = f => asking?.id === f.id ? `<div class="field wide notice">${notice(f.withdrawn, f.id)}</div>` : '';
function jobText(j) {
  if (j.step === 'ok') return j.way === 'link' ? T`Checked and shared from your disk. Keep it connected.` : T`Copied and checked, file by file. If you want, you can delete the original.`;
  if (j.step === 'bad') return T`Not identical to the archive online, so it is not used. Your files are untouched.`;
  if (j.step === 'check') return T`Checking every file. It can take hours, and you can close the page.`;
  if (j.step === 'upload') return sending?.id === j.id ? T`Sending: ${part(sending.done, j.size)}%. Keep this page open.` : T`Interrupted. Choose the same folder again and it goes on from there.`;
  return j.way === 'link' ? T`Getting ready` : T`Copying: ${part(j.done, j.size)}%. You can close the page.`;
}
/* It looks around while the search goes on, and holds what it has found. It is always there, so nothing moves when a search starts. */
function drawMineFace() {
  const s = M.search, mood = s && !s.done || here?.wait ? 'looking' : s?.found.length || here?.found?.length ? 'found' : '';
  setText($('#mineFace'), dodo(1, { mood }));
}
function drawMine() {
  if (!M) return;
  if (M.locked) {  // without the password only the names of the archives are known
    setText(box, M.names.map(n => mineRow(esc(n), '', '')).join('') + mineRow(T`Your disks`, T`The password is needed to see them`, SHOW()));
    return;
  }
  drawMineFace();
  const s = M.search, busy = s && !s.done;
  const jobs = M.jobs.map(j => mineRow(esc(j.name), `${jobText(j)}${j.from ? ` <span class="path">${esc(j.from)}</span>` : ''}`,
    `${sizeText(j.size)} ${j.step === 'ok' || j.step === 'bad' ? mineButton('minedone', j.id, T`OK`) : j.step === 'upload' && sending?.id !== j.id ? mineButton('minedone', j.id, T`Cancel`, 'bq') : ''}`, 'wide'));
  const disks = M.disks.map(d => mineRow(esc(d.path), busy && s.path === d.path ? T`Looking: ${pl(s.files, 'file', 'files')} so far` : G(d.size),
    busy ? (s.path === d.path ? mineButton('minestop', '1', T`Stop`, 'bq') : '') : mineButton('minelook', d.path, T`Search`)));
  const found = (s?.found ?? []).map(f => mineRow(esc(f.name), `${copiesText(f.seeders)} <span class="path">${esc(f.path)}</span>`,
    `${sizeText(f.size)} ${mineActs(f, mineButton('minelink', f.id, T`Use from here`) + mineButton('minecopy', f.id, T`Copy to Lastcopy`))}`, 'wide') + mineNotice(f));
  const nothing = s?.done && s.nothing ? `<p class="m">${T`Nothing rare in ${esc(s.path)}: ${pl(s.files, 'file', 'files')} compared.`}</p>` : '';
  const closed = s?.done && s.unreadable ? `<p class="m">${T`Folders or files Lastcopy has no permission to read: ${s.unreadable}`}</p>` : '';
  const mineHere = !here ? '' : here.wait ? `<p class="m">${T`Comparing ${pl(here.files, 'file', 'files')}`}</p>`
    : here.found.length ? here.found.filter(f => !M.jobs.some(j => j.id === f.id && j.step !== 'upload')).map(f => mineRow(esc(f.name), `${copiesText(f.seeders)} <span class="path">${esc(f.root)}</span>`,
      `${sizeText(f.size)} ${sending ? '' : mineActs(f, mineButton('minesend', f.id, T`Send to Lastcopy`))}`, 'wide') + mineNotice(f)).join('')
    : `<p class="m">${here.problem ? T`Lastcopy is not responding` : T`Nothing rare in that folder: ${pl(here.files, 'file', 'files')} compared.`}</p>`;
  setText(box, jobs.join('') + found.join('') + (found.length ? `<p class="m">${T`Use from here: nothing is moved, the disk must stay connected. Copy: it takes space, then you can unplug the disk or delete the original.`}</p>` : '') + disks.join('') + nothing + closed);
  setText($('#mineHere'), mineHere);
  $('#mineChoose').disabled = !!sending || !!here?.wait;
}
async function loadMine() {
  const ticket = ++asked;
  try {
    const r = await fetch('/mine.json');
    if ((r.ok || r.status === 401) && ticket === asked) { M = await r.json(); drawMine(); }
  } catch { /* refresh() reports it if Lastcopy is off */ }
}
const command = (action, data = {}, done) => send({ action, ...data }, m => { done ? done() : m && say(m); loadMine(); });

/* ---------- a disk of this computer ---------- */
async function compare(list) {
  const files = [...list].map(f => ({ f, path: f.webkitRelativePath || f.name })).filter(x => !JUNK.test(x.path));
  here = { wait: true, files: files.length, found: [] }; drawMine();
  try {
    const rare = await (await fetch('/rare.json')).json(), bySize = Map.groupBy ? Map.groupBy(rare, t => t.size) : rare.reduce((m, t) => m.set(t.size, [...(m.get(t.size) ?? []), t]), new Map);
    const weights = new Map;
    for (const { f, path } of files) {
      for (let i = path.indexOf('/'); i > 0; i = path.indexOf('/', i + 1)) { const k = path.slice(0, i); weights.set(k, (weights.get(k) ?? 0) + f.size); }
      weights.set(path, f.size);
    }
    const possible = new Map;
    for (const [root, size] of weights) for (const t of bySize.get(size) ?? []) possible.set(t.id, { t, roots: [...(possible.get(t.id)?.roots ?? []), root] });
    for (const { t, roots } of possible.values()) {
      const r = await fetch('/expect.json?id=' + t.id);
      if (!r.ok) continue;
      const expected = await r.json();
      for (const root of roots) {
        const pairs = pair(expected, root, files);
        if (pairs) { here.found.push({ ...t, root, pairs }); break; }
      }
    }
  } catch { here.problem = true; }
  here.wait = false; drawMine();
}
/* The same rule as Layout.pair in mine.py: by name, otherwise by size if only one weighs that much. */
function pair(expected, root, files) {
  const alone = files.find(x => x.path === root);
  if (alone) return expected.length === 1 && expected[0].path === alone.f.name ? [{ ...expected[0], f: alone.f }] : null;
  const inside = files.filter(x => x.path.startsWith(root + '/')), byPath = new Map(inside.map(x => [x.path.slice(root.length + 1).normalize(), x.f]));
  const taken = new Set, result = expected.map(e => { const f = byPath.get(e.path.normalize()); if (f?.size === e.size) { taken.add(f); return { ...e, f }; } return e; });
  for (const e of result) {
    if (e.f) continue;
    const same = inside.filter(x => x.f.size === e.size && !taken.has(x.f));
    if (same.length !== 1) return null;
    e.f = same[0].f;
  }
  return result;
}
const put = (id, x, progress) => new Promise((ok, no) => {
  const r = new XMLHttpRequest;
  r.open('PUT', `/upload?id=${id}&n=${x.n}`);
  r.upload.onprogress = e => progress(e.loaded);
  r.onload = () => r.status === 200 ? ok() : no(Error(r.status));
  r.onerror = no;
  r.send(x.f);
});
async function sendFiles(id) {
  const t = here.found.find(f => f.id === id);
  sending = { id, done: 0 }; drawMine();
  try {
    const there = new Map((await (await fetch('/expect.json?id=' + id)).json()).map(e => [e.n, e.here]));
    let before = 0;
    for (const x of t.pairs) {
      if (!there.get(x.n)) await put(id, x, now => { const p = part(sending.done, t.size); sending.done = before + now; if (part(sending.done, t.size) !== p) drawMine(); });
      before += x.size; sending.done = before;
    }
    sending = null;
    command('mine_sent', { id }, () => {});
  } catch {
    sending = null; say(T`Sending stopped. Choose the same folder again to go on.`); here = null; loadMine();
  }
}
addEventListener('beforeunload', e => { if (sending) e.preventDefault(); });
$('#mineChoose').addEventListener('click', () => picker.click());
picker.addEventListener('change', () => { if (picker.files.length) compare(picker.files); });
$('#mine').addEventListener('click', e => {
  let d = e.target.closest('button')?.dataset;
  if (!d) return;
  const id = d.minelink ?? d.minecopy ?? d.minesend, f = id && [...M?.search?.found ?? [], ...here?.found ?? []].find(f => f.id === id);
  if (f?.withdrawn && !f.withdrawn.told) { asking = { id, d: { ...d }, f }; drawMine(); return; }
  if ('unread' in d) { e.stopPropagation(); asking = null; drawMine(); return; }
  if (d.read) { e.stopPropagation(); send({ action: 'told', id: asking.f.withdrawn.id }); asking.f.withdrawn.told = true; d = asking.d; asking = null; }
  if (d.minelook) command('mine_look', { path: d.minelook }, () => {});
  else if (d.minestop) command('mine_stop', {}, () => {});
  else if (d.minelink) command('mine_use', { id: d.minelink, way: 'link' }, () => {});
  else if (d.minecopy) command('mine_use', { id: d.minecopy, way: 'copy' }, () => {});
  else if (d.minedone) command('mine_dismiss', { id: d.minedone }, () => {});
  else if (d.minesend) command('mine_start', { id: d.minesend }, () => sendFiles(d.minesend));
});
setInterval(() => { if (!D.hidden && (M?.search && !M.search.done || M?.jobs?.some(j => j.step === 'files' || j.step === 'check'))) loadMine(); }, 3000);
setInterval(() => { if (!D.hidden) loadMine(); }, 30000);  // a disk just connected
loadMine();

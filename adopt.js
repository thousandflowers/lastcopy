/* Three questions to find which archive to adopt. The sums are done here, on the real list of sources. */
const HOW_MANY = 3;
const firstTheme = (f, themes) => f.topics.find(a => !themes.length || themes.includes(a));

/* How many rare torrents fit, roughly: the catalog only has the total size and how many they are. */
const fit = (f, space) => f.rare_gb <= space ? f.rare : Math.floor(space / (f.rare_gb / f.rare));
const ORDERS = {
  risk: (a, b) => b.rare / b.torrent - a.rare / a.torrent || b.fit - a.fit || b.rare_gb - a.rare_gb,
  whole: (a, b) => b.rare_gb - a.rare_gb || b.rare - a.rare,
};
/* The suitable sources, best first. As long as possible, one per topic. */
function choose(sources, { themes, space, mode }) {
  const suitable = sources.filter(f => f.rare > 0 && f.torrent > 0 && !f.blocked && !f.sensitive && firstTheme(f, themes))
    .map(f => ({ ...f, fit: fit(f, space), theme: firstTheme(f, themes) }))
    .filter(f => mode === 'whole' ? f.rare_gb <= space : f.fit > 0)
    .sort((a, b) => a.enabled - b.enabled || ORDERS[mode](a, b) || a.name.localeCompare(b.name));
  const seen = new Set, firsts = suitable.filter(f => !seen.has(f.theme) && seen.add(f.theme));
  return [...firsts, ...suitable.filter(f => !firsts.includes(f))].slice(0, HOW_MANY);
}
if (typeof module !== 'undefined') module.exports = { choose };

if (typeof document !== 'undefined') {
  const $ = q => document.querySelector(q), form = $('#questions'), steps = [...document.querySelectorAll('fieldset')];
  const esc = x => String(x).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
  let sources = [], topics = [], step = 0, had = 0;

  const answers = () => {
    const d = new FormData(form);
    return { themes: d.getAll('theme'), space: +d.get('space'), mode: d.get('mode') };
  };
  const sizeText = gb => gb ? `${gb.toLocaleString(LOCALE)} GB` : T`less than 0.1 GB`;
  function why(f, space) {
    const rare = f.torrent === 1 ? T`Its only torrent is rare` : f.rare === f.torrent ? T`All of its ${f.torrent} torrents are rare` : T`${pl(f.rare, 'rare torrent', 'rare torrents')} of ${f.torrent}`;
    const amount = sizeText(f.rare_gb);
    if (f.fit >= f.rare) return f.rare === 1 ? T`${rare}, ${amount}. It fits in your ${space} GB.` : T`${rare}, ${amount}. They all fit in your ${space} GB.`;
    return f.fit === 1 ? T`${rare}, ${amount}. About ${1} fits in your ${space} GB.` : T`${rare}, ${amount}. About ${f.fit} fit in your ${space} GB.`;
  }
  const card = (f, space) => `<li><p class="m">${esc(tr(topics.find(a => a.id === f.theme)?.name ?? ''))}</p><h2>${esc(f.name)}</h2>${f.description ? `<p class="d">${esc(f.description)}</p>` : ''}<p>${why(f, space)}</p>
    <div class="acts">${f.enabled ? `<span class="already">${T`Already adopted`}</span>` : `<button class="b p" type="button" data-adopt="${esc(f.id)}">${T`Adopt with Lastcopy`}</button>`}<a class="b" href="${esc(f.link)}" target="_blank" rel="noreferrer">${T`Open on ${esc(f.site)}`}</a></div><p class="after" role="status"></p></li>`;
  /* Turning on a source is not enough if Lastcopy has no room: better say so at once. */
  function whatNow(f, s) {
    const GB = 1e9, average = f.rare_gb / f.rare, limit = s.settings.values.max_per_torrent / GB;
    const left = Math.max(0, Math.floor((s.space.maximum - s.space.used_or_promised) / GB));
    if (average > limit) return T`Source on, but its torrents are about ${Math.round(average)} GB and Lastcopy's limit is ${Math.round(limit)} GB each. Change it under Space.`;
    if (average > left) return T`Source on, but Lastcopy has ${left} GB left. Give it more space to make it fit.`;
    return s.mode === 'automatic' ? T`Source on. Lastcopy downloads by itself when the time comes.` : T`Source on. The first proposals arrive in about a day, and it asks you before downloading.`;
  }

  function show(n, focused = true) {
    step = n;
    const ended = n === steps.length;
    steps.forEach((p, i) => { p.hidden = i !== n; });
    $('#counter').textContent = ended ? T`Result` : T`Question ${n + 1} of ${steps.length}`;
    const n0 = pieces(n / steps.length);
    $('#face').innerHTML = dodo(n / steps.length, { before: had < n0 ? had : Infinity });  // one third for each answer
    had = n0;
    $('#back').hidden = !n; $('#next').hidden = ended; $('#result').hidden = !ended;
    $('#back').textContent = ended ? T`Change answers` : T`Back`;
    $('#next').textContent = n === steps.length - 1 ? T`See which` : T`Next`;
    if (ended) result();
    if (focused) { scrollTo(0, 0); (ended ? $('#result h1') : steps[n].querySelector('legend')).focus({ preventScroll: true }); }
  }
  function result() {
    const r = answers(), choices = choose(sources, r);
    $('#result h1').textContent = choices.length ? T`${pl(choices.length, 'archive', 'archives')} for you` : T`Nothing suitable for now`;
    $('#result ul').innerHTML = choices.map(f => card(f, r.space)).join('');
    $('#note').textContent = choices.length ? T`You can adopt without Lastcopy too: open the site, download the torrent and leave the program that shares it running.`
      : T`Try more space, other topics, or choosing where the risk is highest.`;
  }
  async function adopt(b) {
    const status = b.closest('li').querySelector('.after'), id = b.dataset.adopt;
    b.disabled = true; status.textContent = T`One moment`;
    let text = T`Lastcopy is not responding, nothing was changed`;
    try {
      const r = await fetch('/command', { method: 'POST', body: new URLSearchParams({ action: 'source', id, enabled: 'yes' }) });
      if (r.status === 401) text = T`Lastcopy's password is needed, nothing was changed`;
      else {
        const x = await r.json();
        text = translateServer(x.message);
        if (x.ok) {
          text = whatNow(sources.find(f => f.id === id), x.state);
          sources = sources.map(f => f.id === id ? { ...f, enabled: true } : f);
          b.outerHTML = `<span class="already">${T`Adopted`}</span>`;
        }
      }
    } catch { /* text is already set */ }
    b.disabled = false; status.textContent = text;
  }
  form.addEventListener('submit', e => { e.preventDefault(); show(step + 1); });
  $('#back').addEventListener('click', () => show(step === steps.length ? 0 : step - 1));
  document.addEventListener('click', e => { const b = e.target.closest('[data-adopt]'); if (b) adopt(b); });

  Promise.all(['/sources.json', '/topics.json'].map(x => fetch(x).then(r => r.ok ? r.json() : Promise.reject(r.status)))).then(([f, a]) => {
    sources = f.map(translated);
    // Only the topics that have something rare to save today.
    topics = a.filter(x => f.some(y => y.rare > 0 && !y.blocked && !y.sensitive && y.topics.includes(x.id)));
    $('#themes').innerHTML = topics.map(x => `<label><input type="checkbox" name="theme" value="${esc(x.id)}"><span>${esc(tr(x.name))}</span></label>`).join('');
    form.hidden = false;
    show(0, false);
  }).catch(() => { $('#counter').textContent = T`Lastcopy is not responding. Try again in a minute.`; });
}

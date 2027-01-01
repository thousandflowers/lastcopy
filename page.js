/* Lastcopy's page. The server decides; here we draw and try the effect of values not saved yet. */
const D = document, $ = q => D.querySelector(q), GB = 1e9, EASE = 'cubic-bezier(.22,1,.36,1)';
const FIELDS = { tot: 'max_total', free: 'min_free', max: 'max_per_torrent' }, MIN_FREE = 10;
const reducedMotion = matchMedia('(prefers-reduced-motion:reduce)');
// Everything that comes from the sites goes through here before becoming HTML.
const esc = x => String(x).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const inUnits = (x, unit) => `${x.toLocaleString(LOCALE, { maximumFractionDigits: 1 })} ${unit}`;
const G = b => b < GB / 10 ? inUnits(b / 1e6, 'MB') : inUnits(b / GB, 'GB'), wholeGB = b => Math.round(b / GB);
const sum = (v, f = t => t.size) => v.reduce((s, t) => s + f(t), 0);

let S = null;                                   // the last state sent by the server
const st = { tot: 0, free: 0, max: 0, saved: [0, 0, 0], sel: null, conf: null, notice: null, hov: null, fromBar: false, rejectedList: false, hints: {}, wave: false, step: 0 };
let live = false, dragging = false, toast = null, timer;

/* ---------- sums ---------- */
const maximum = () => Math.min(st.max, st.tot);  // a torrent cannot exceed the whole space
const values = () => [st.tot, st.free, maximum()];
const isChanged = () => values().some((x, i) => x !== st.saved[i]);
const isOn = () => S.is_on, halted = () => S.paused || !isOn();
const freeSpace = () => S.space.free_on_disk;
const stored = () => S.kept.filter(t => !t.link);  // those shared from your own files take no space
const toDownload = () => sum(S.waiting) + sum(stored(), t => t.missing);
/* the disk as drawn: what is free now plus what Lastcopy has already filled */
const diskSize = () => (freeSpace() === null ? (st.tot + st.free) * GB : freeSpace() + sum(stored(), t => t.size - t.missing)) || GB;
/* what is on the disk and Lastcopy did not put there */
const otherFiles = () => freeSpace() === null ? 0 : Math.max(0, S.space.total - diskSize());
const percent = t => t.completed ? 100 : Math.min(99, Math.floor(100 * (1 - t.missing / t.size)));
const share = t => t.completed ? 1 : 1 - t.missing / t.size;
const speedText = v => v < 1e6 ? `${Math.round(v / 1e3)} KB/s` : `${(v / 1e6).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} MB/s`;

/* Preview: the same sums as _fill in brain.py. After Save the server's answer counts. */
function fill() {
  if (freeSpace() === null) return [];
  let used = sum(S.waiting) + sum(stored()), missing = toDownload();
  return S.candidates.filter(t => {
    const fits = t.size <= maximum() * GB && used + t.size <= st.tot * GB && freeSpace() - missing - t.size >= st.free * GB;
    if (fits) { used += t.size; missing += t.size; }
    return fits;
  });
}
/* Preview: the same sums as to_release in brain.py. */
function toRelease() {
  let excess = sum(stored()) - st.tot * GB;
  const others = t => t.seeders - (t.completed ? 1 : 0), list = [];
  for (const t of stored().sort((a, b) => b.said_yes - a.said_yes || others(b) - others(a))) {
    if (excess <= 0) break;
    list.push(t); excess -= t.size;
  }
  return list.filter(t => t.said_yes || excess + t.size > 0 || !(excess += t.size, true)).map(t => t.id);
}
function entries(trying = isChanged()) {
  const gone = new Set(trying ? toRelease() : S.to_release_for_space.map(t => t.id));
  const real = new Set(S.suggested.map(t => t.id));
  const fresh = t => S.provisional ? 'maybe' : real.has(t.id) ? 'fresh' : 'later';
  const minePart = S.kept.map(t => ({ ...t, mine: true, percent: percent(t), share: share(t), copies: Math.max(0, t.seeders - (t.completed ? 1 : 0)),
    state: t.said_yes ? 'leaving' : gone.has(t.id) ? 'over' : t.asks_to_release ? 'safe' : t.completed ? 'mine' : 'arriving' }));
  const more = [...S.waiting.map(t => ({ ...t, state: 'approved' })),
    ...(trying || S.provisional ? fill() : S.suggested).map(t => ({ ...t, state: fresh(t) }))];
  return [...minePart.sort((a, b) => b.size - a.size), ...more.map(t => ({ ...t, mine: false, percent: 0, share: 0, copies: t.seeders }))];
}

/* ---------- when nothing more fits ---------- */
/* The first rare archive left out and what lets it in: more space if the disk has it, otherwise the safest one goes. */
function nextMove() {
  if (freeSpace() === null || isChanged() || S.provisional || !S.candidates.length || fill().length) return null;
  const used = sum(S.waiting) + sum(S.kept), room = freeSpace() - toDownload() - st.free * GB, top = limits('tot')[1];
  const total = t => Math.max(st.tot, Math.ceil((used + t.size) / GB)), t = S.candidates.find(t => t.size <= room && total(t) <= top);
  if (t) {
    const tot = total(t), max = Math.max(st.max, Math.ceil(t.size / GB));
    return { tot, max, left: t, why: tot > st.tot ? T`The space is full.` : T`A rare archive is over the size limit.`,
      press: tot > st.tot ? T`Raise the space to ${tot} GB` : T`Raise the limit to ${max} GB` };
  }
  const first = S.candidates[0], others = k => k.seeders - (k.completed ? 1 : 0), safest = [...S.kept].sort((a, b) => others(b) - others(a))[0];
  if (!safest || others(safest) <= first.seeders) return { left: first, why: T`The disk is full.` };
  return { left: first, why: T`The disk is full. The safest archive can make room.`, open: safest.id, press: T`Show me which` };
}

/* ---------- words ---------- */
const clock = iso => iso ? `${+iso.slice(11, 13)}:${iso.slice(14, 16)}` : '';
/* How many complete archives were verified and found good: [value, explanation]. */
function verifiedFiles(completed) {
  const broken = completed.filter(t => t.damaged && t.missing), checking = completed.find(t => t.verifying), every = S.preferences.verify_days;
  return [T`${completed.filter(t => t.verified_at && !t.missing).length} of ${completed.length}`,
    broken.length ? T`Damaged files in ${broken.map(t => t.name).join(', ')}: downloading them again` : checking ? T`Checking ${checking.name} now`
      : every ? T`At night: one day after the download, then every ${pl(every, 'day', 'days')}` : T`Off, turn it on under Rules`];
}
/* Whether this can be reached from the internet: [value, explanation]. */
function reachability(f) {
  if (!S.preferences.check_port) return [T`Unknown`, T`The check is off`];
  if (!f || (f.ipv4 === null && f.ipv6 === null)) return [T`Unknown`, T`The check did not respond, I will try again`];
  if (f.ipv4 && f.ipv6 !== false) return [T`Yes`, T`Others can connect to you`];
  if (f.ipv4 || f.ipv6) return [f.ipv4 ? T`IPv4 only` : T`IPv6 only`, T`People on ${f.ipv4 ? 'IPv6' : 'IPv4'} cannot connect to you first. The port is ${f.port}`];
  return [T`No`, T`You only share with people you contact. Open port ${f.port} on the router and the firewall`];
}
function firstChoices() {
  const when = new Date(S.first_choices_from), today = new Date(S.updated);
  if (!S.first_choices_from) return T`Waiting for the first check`;
  if (when <= today) return T`First choices after the next check`;
  return T`First choices ${when.toDateString() === today.toDateString() ? T`today` : T`tomorrow`} after ${clock(S.first_choices_from)}`;
}
const CHANCE = ' ' + T`Partly by chance, so each Lastcopy saves different ones.`;
const FIRST = { rare: T`Archives with a single copy come first, then the most wanted, as long as they fit.`, wanted: T`Archives with the most people waiting come first, as long as they fit.`, many: T`The smallest archives come first, so more of them fit.`, efficient: T`Archives that help most for each GB used come first.`, cited: T`Archives most cited by other research come first, then the rarest.`,
  hard: T`Archives chosen by hand because they are hard to make again come first, then the rarest.`, mix: T`One chosen by hand, one useful to research and one rare, in turn.` };
const goalTimes = () => S.preferences.goal.toLocaleString(LOCALE);
const until = t => ({ needed: T`It stays until there are ${S.preferences.safe_copies} other complete copies online for ${pl(S.preferences.safe_days, 'day', 'days')} in a row, confirmed by the trackers.` + ' ' + T`Then it waits a little longer, so as not to leave together with other Lastcopys.`, always: T`It stays forever.`,
  goal: `${T`You have given back ${G(t.uploaded)} of ${G(t.size * S.preferences.goal)}.`}${S.preferences.keep_rare ? ' ' + T`If it is still rare, it stays anyway.` : ''}` })[S.preferences.seed];
function arrivalSpeed(l) {
  const v = sum(l, t => t.speed);
  return v ? speedText(v) : T`looking for people who have the files`;
}
function arrivalText(l) {
  return l.length === 1 ? T`${l[0].name} at ${l[0].percent}%` : T`Downloading ${l.length} archives`;
}
/* Why the queue is where it is, readable without opening it. */
function queueText(l) {
  const arriving = l.filter(t => t.state === 'arriving');
  if (halted()) return T`Downloads and sharing are stopped`;
  if (arriving.length) return `${arrivalText(arriving)}, ${arrivalSpeed(arriving)}`;
  return T`Downloads start within 5 minutes, if there is room.`;
}
/* v: the archives with the saved values. While others are being tried the header stays still, and #save says what would change. */
let savedMove = null;
function title(v) {
  const inState = s => v.filter(t => t.state === s), newOnes = inState('fresh').length + inState('later').length, over = inState('over').length;
  const safe = inState('safe')[0], arrivals = inState('arriving'), arriving = arrivals[0], queue = inState('approved').length;
  if (S.paused) return [T`Paused`, T`Checks continue. Downloading and sharing are stopped.`];
  if (S.engine?.doing) return [T`Preparing the torrent program`, T`It takes a few minutes. You can close the page.`];
  if (S.engine?.kind === 'none') return [T`Connect a torrent program`, T`Without one, Lastcopy only watches.`, { press: T`Choose`, engine: true }];
  if (S.vpn === 'inactive') return [T`Downloads off`, T`Downloads and sharing are stopped. They restart by themselves as soon as the service responds.`];
  if (over) return [pl(over, 'archive does not fit', 'archives do not fit'), T`Choose whether to let them go or give Lastcopy more space. Meanwhile everything stays on the disk.`];
  if (newOnes) return [pl(newOnes, 'archive to approve', 'archives to approve'), FIRST[S.preferences.priority] + CHANCE];
  if (safe) return [S.preferences.seed === 'needed' ? T`${safe.name} has enough copies` : T`${safe.name} has reached the target`, T`You can let it go and make room for a rarer one.`];
  if (begun()) return [T`Lastcopy is looking`, T`${firstChoices()}. You can close the page.`];
  if (isFirst() && st.step === 1) return [T`What comes first when space is short?`, T`Not everything fits. Choose what Lastcopy takes first.`];
  if (isFirst() && st.step === 2) return [T`How much space, and who decides?`, onItsOwn() ? T`It chooses and downloads by itself, within these limits.` : T`It downloads nothing without your OK.`];
  if (isFirst()) return [T`What do you want to save?`, T`Lastcopy keeps alive public archives that are about to disappear.`];
  const complete = S.kept.filter(t => !t.missing).length;
  if (arriving && !complete) return [arrivalText(arrivals), T`${G(sum(arrivals, t => t.size - t.missing))} of ${G(sum(arrivals))}, ${arrivalSpeed(arrivals)}.`];
  if (queue && !arriving) return [T`Everything approved`, isOn() ? T`Downloads start within 5 minutes, if there is room.` : T`Downloads start as soon as the service is on.`];
  const move = isChanged() ? savedMove : (savedMove = nextMove());
  if (arriving) return [T`Looking after ${pl(complete, 'archive', 'archives')}`, [move?.why, T`Still to arrive: ${arrivals.length === 1 ? arrivalText(arrivals) : pl(arrivals.length, 'archive', 'archives')}, ${arrivalSpeed(arrivals)}.`].filter(Boolean).join(' '), move];
  if (S.kept.length) return [T`Looking after ${pl(S.kept.length, 'archive', 'archives')}`, move?.why ?? T`All complete and shared.`, move];
  return [T`No archives to approve`, move?.why ?? T`With this space and the current numbers, none is suitable.`, move];
}
/* The dodo says the same thing as the title: whole when nothing is missing, asleep when paused, a shadow when downloads are off. */
let shown = null;
function drawFace(v) {
  const inState = s => v.filter(t => t.state === s), arriving = inState('arriving'), waits = inState('fresh').length + inState('later').length;
  const first = arriving.length && !waits && !S.kept.some(t => !t.missing);  // with something already complete, the title no longer counts the download
  const done = S.paused ? 1 : S.vpn === 'inactive' ? 0 : begun() ? S.readings / 5 : first ? sum(arriving, t => t.size - t.missing) / sum(arriving) : 1;
  const all = !waits && !arriving.length && inState('approved').length, mood = S.paused ? 'asleep' : all && shown ? 'glad' : '';
  const n = pieces(done), key = `${n} ${S.paused} ${all}`;
  if (shown?.key === key) return;
  $('#face').innerHTML = dodo(done, { mood, before: !shown || shown.paused || S.paused || shown.n === n ? Infinity : shown.n < n ? shown.n : 0 });  // less than before: something new has begun
  shown = { key, n, paused: S.paused };
}
const sinceDays = t => t.days ? T`On the disk for ${pl(t.days, 'day', 'days')}.` : T`On the disk since today.`;
const linkText = t => t.link === true ? T`Shared from your own files, which stay where they are` : t.lost ? T`Its disk is not connected. Sharing goes on when you connect it again.` : t.missing ? T`The files on your disk have changed, so it is no longer shared. They are untouched.`
  : T`Shared from your own files, which stay where they are: ${esc(t.link)}`;
const reasonText = t => st.conf === t.id && t.link ? T`Lastcopy stops sharing it. Your files stay where they are.` : st.conf === t.id
  ? [T`The files of ${esc(t.name)} are deleted from the disk right away.`, t.copies === 1 ? T`1 complete copy remains online.` : T`${t.copies} complete copies remain online.`, t.copies < 3 ? T`It is among the last copies left.` : ''].join(' ')
  : ({
    fresh: () => t.copies > 1 ? T`It has only ${t.copies} complete copies and fits in the space left after the rarest ones.`
      : t.waiting ? T`Only one complete copy is left, and ${pl(t.waiting, 'person is', 'people are')} trying to download it.` : T`Only one complete copy is left.`,
    later: () => T`It joins the choices if you save these values.`,
    maybe: () => T`Provisional choice, based on current numbers. Checks done: ${S.readings} of 5.`,
    approved: () => isOn() ? T`Approved. The download starts within 5 minutes, if there is room.` : T`Approved. The download starts as soon as the service is on.`,
    mine: () => t.link ? linkText(t) : `${sinceDays(t)} ${until(t)}`,
    arriving: () => `${T`Downloaded ${G(t.size - t.missing)} of ${G(t.size)}.`}${stop(t) ? ' ' + T`It resumes from here.` : ''}`,
    safe: () => S.preferences.seed === 'goal' ? `${sinceDays(t)} ${T`You have given back ${G(t.uploaded)}: target reached. If you do nothing, it stays.`}` : `${sinceDays(t)} ${T`It has ${t.copies} other complete copies, so you can make room for a rarer one. If you do nothing, it stays.`}`,
    over: () => [T`They do not all fit in the chosen space, and this is among the safest.`, t.copies < 3 ? T`Careful: it is still among the last copies left.` : '', T`Nothing is deleted without your OK.`].filter(Boolean).join(' '),
    leaving: () => T`You said yes. I will let it go as soon as I can, at most one a day.`,
  })[t.state]();

/* ---------- what changed since you keep them ---------- */
/* Complete copies online when it was chosen: the last check before that moment, or the first one there is. */
function copiesBefore(t) {
  const since = Date.parse(t.since) / 1000, h = t.network_history;
  return (h.filter(r => r[0] <= since).at(-1) ?? h[0])?.[1] ?? null;
}
/* Copies kept by other people: this one would make every archive look better. */
const others = t => t.seeders - (t.completed ? 1 : 0);
const grew = t => copiesBefore(t) !== null && others(t) > copiesBefore(t);
const beforeAndNow = (from, to) => `<span class="ticks" aria-hidden="true">${Array.from({ length: Math.min(10, Math.max(5, to)) }, (_, i) => `<i class="${i < from ? 'yes' : i < to ? 'new' : ''}"></i>`).join('')}</span>`;
const tile = (name, value, below, long = '') => `<div class="tile"><p>${name}</p>${value ? `<b${long}>${value}</b>` : ''}${below}</div>`;
function drawSummary() {
  const topics = A.filter(a => picked.has(a.id)).map(a => tr(a.name)), change = `<button class="bq" data-change>${T`Change`}</button>`;
  $('#impact').hidden = false;
  setText($('#impact'), tile(T`What it looks for`, esc(way() === 'topics' && topics.length ? topics.join(', ') : way() === 'hand' ? T`The sources you chose` : T`The most precious and at risk`), `<p class="m">${ORDERS[S.preferences.priority] ?? MODES[S.preferences.priority]}</p>${change}`, ' class="text"')
    + tile(T`Who decides`, onItsOwn() ? T`Run on its own` : T`Always ask me`, `<p class="m">${onItsOwn() ? T`It downloads and lets go without asking you` : T`You choose one by one`}</p>${change}`, ' class="text"')
    + tile(T`Checks`, T`${S.readings} of ${5}`, `<p class="m">${T`Several in a day, so it does not pick an archive that was rare for just an hour`}</p><span class="steps" aria-hidden="true">${Array.from({ length: 5 }, (_, i) => `<i class="${i < S.readings ? 'yes' : ''}"></i>`).join('')}</span>`, ' class="text"'));
}
function drawImpact() {
  if (begun()) { drawSummary(); return; }
  const better = S.kept.filter(grew), best = [...better].sort((a, b) => copiesBefore(a) - copiesBefore(b) || others(b) - others(a))[0];
  const show = S.kept.length > 0 && (best || S.uploaded_total);
  $('#impact').hidden = !show;
  if (!show) return;
  setText($('#impact'), (best ? `<div class="tile"><p>${esc(best.name)}</p><b>${T`From ${copiesBefore(best)} to ${others(best)} copies`}</b><p class="m">${T`copies besides yours`}</p>${beforeAndNow(copiesBefore(best), others(best))}</div>` : '')
    + `<div class="tile"><p>${T`Archives now safer`}</p><b>${T`${better.length} of ${S.kept.length}`}</b><p class="m">${T`have more copies than before`}</p></div>`
    + `<div class="tile"><p>${T`Given to others`}</p><b>${G(S.uploaded_total)}</b><p class="m">${T`sent from your disk`}</p></div>`);
}

/* ---------- first visit ---------- */
/* After Start the choices become a summary, until someone presses Change. */
const begun = () => isFirst() && S.begun && !st.edit, choosing = () => isFirst() && !begun();
const isFirst = () => S.provisional && !S.kept.length && !S.waiting.length;
const PEEK = 5, picked = new Set;  // the topics chosen on this page
function drawFirst(v) {
  const first = isFirst();
  D.body.classList.toggle('first', first); D.body.classList.remove('begun'); D.body.classList.toggle('more', !!st.more);
  $('#pick').hidden = $('#wait').hidden = $('#more').hidden = !first;
  D.querySelectorAll('[data-first]').forEach(e => { e.hidden = !first; });
  $('.listing').hidden = first && !v.length;
  if (!first) return;
  D.body.classList.toggle('begun', begun());
  const none = way() === 'topics' && !picked.size, noSource = way() === 'hand' && !F?.some(f => f.enabled);
  $('#order').hidden = false; $('#nav').hidden = begun();
  D.body.classList.toggle('hand', way() === 'hand');
  D.querySelectorAll('[data-order]').forEach(b => b.setAttribute('aria-pressed', b.dataset.order === S.preferences.priority));
  $('#nav button').hidden = !st.step; $('#forward').hidden = st.step === 2; $('#forward').disabled = none || noSource;
  $('#stepNote').textContent = none ? T`Choose at least one topic` : noSource ? T`Turn on at least one source` : T`${st.step + 1} of ${3}`;
  $('#nav').querySelectorAll('i').forEach((e, i) => { e.className = i <= st.step ? 'yes' : ''; });
  drawPresets();
  D.querySelectorAll('[data-auto]').forEach(b => b.setAttribute('aria-pressed', (b.dataset.auto === 'yes') === onItsOwn()));
  $('#begin').textContent = S.begun ? T`Done` : T`Start looking`;
  $('#begin').disabled = none || noSource;
  $('#beginNote').textContent = `${T`${pl(v.length, 'archive fits', 'archives fit')} now.`} ${firstChoices()}`;
  $('#peekNote').textContent = v.length > PEEK ? T`And ${v.length - PEEK} more. They can change until then` : T`They can change until then`;
  $('#more').textContent = st.more ? T`Hide sources and settings` : T`Show sources and settings`;
}
/* ---------- the three steps ---------- */
function goStep(n) {
  st.step = Math.max(0, Math.min(2, n)); st.more = false;
  if (st.step === 2 && !S.begun) fitMax();
  draw(); scrollTo({ top: 0 }); $('#h').focus({ preventScroll: true });
}
/* The largest archive follows the space, so one alone does not fill a small disk. Many archives: only small ones. */
const SMALL = 15, maxFor = tot => tot <= 50 ? 10 : tot <= 200 ? 50 : 80;
function fitMax() { st.max = Math.min(maxFor(st.tot), S.preferences.priority === 'efficient' ? SMALL : Infinity); }
const generous = () => Math.floor(Math.min(freeSpace() / GB * .7, limits('tot')[1]));
function drawPresets() {
  if (freeSpace() === null) return;
  const top = limits('tot')[1], sizes = [[50, T`Light`], [200, T`Balanced`], [generous(), T`Generous`]];
  setText($('#presets'), sizes.map(([n, name]) => `<button data-preset="${n}" aria-pressed="${st.tot === n}"${n > top || n < 1 ? ' disabled' : ''}><b>${name}</b><span>${n} GB</span></button>`).join(''));
}
/* Why an archive was chosen, in two words next to its name. */
const badge = t => t.curated ? T`Chosen by hand` : t.cited ? T`Cited ${t.cited[0]} times` : t.waiting ? pl(t.waiting, 'person waiting', 'people waiting') : t.seeders === 1 ? T`Last copy` : '';
const ORDERS = { mix: T`The most useful and hard to replace`, rare: T`The closest to disappearing`, efficient: T`As many archives as possible` };
/* Who decides: what was pressed here, sent with Start, otherwise what the server remembers. */
const onItsOwn = () => st.auto ?? S.preferences.automatic;
/* Which way is chosen: what was pressed here, otherwise what the server remembers. */
const way = () => st.way ?? (S.topics[0] === 'hand' ? 'hand' : S.topics.length ? 'topics' : 'any');
function drawPicks() {
  if (!S || !isFirst()) return;
  if (!st.way) for (const a of S.topics) if (a !== 'hand') picked.add(a);
  const ready = F?.length, on = ready ? F.filter(f => f.enabled).length : 0, chosen = way(), names = [...new Set(S.candidates.filter(t => t.seeders === 1).map(t => tr(t.collection)))].slice(0, 3);
  D.querySelectorAll('[data-way]').forEach(b => b.setAttribute('aria-pressed', b.dataset.way === chosen));
  $('#egAny').textContent = chosen === 'any' && names.length ? T`Right now: ${names.join(', ')}` : T`For example old newspapers or ocean expeditions`;
  $('#egHand').textContent = ready ? T`${ready} sources to choose from` : '';
  $('#picksBox').hidden = chosen !== 'topics';
  $('#pickNote').textContent = !picked.size ? T`Press one or more topics`
    : on && S.topics.length ? T`Lastcopy looks only here, in ${pl(on, 'source', 'sources')}` : T`The list of sources arrives in a few minutes, then Lastcopy starts looking here`;
  setText($('#picks'), A.map(a => `<button data-pick="${a.id}" aria-pressed="${picked.has(a.id)}"${ready && !F.some(f => f.topics.includes(a.id)) ? ' disabled' : ''}>${esc(tr(a.name))}</button>`).join(''));
  if (begun()) drawSummary();
}
/* The server turns on the sources of these topics, also those that arrive later. None: the ones Lastcopy starts with. */
function applyPicks() {
  const chosen = st.way === 'topics' ? [...picked] : st.way === 'hand' ? ['hand'] : [];
  drawPicks();
  if (chosen.join() !== S.topics.join()) { S = { ...S, topics: chosen }; send({ action: 'topics', id: chosen.join(' ') }); }
}
function begin() {
  hush(); st.edit = false;
  if (isChanged()) send({ action: 'save', ...Object.fromEntries(Object.values(FIELDS).map((n, i) => [n, values()[i]])) });
  if (onItsOwn() !== S.preferences.automatic) send({ action: 'preferences', automatic: onItsOwn() ? 'yes' : 'no' });
  S = { ...S, begun: true, preferences: { ...S.preferences, automatic: onItsOwn() } };
  st.auto = null;
  send({ action: 'begin' });
  draw(); scrollTo({ top: 0, behavior: reducedMotion.matches ? 'auto' : 'smooth' });
}
function pickTopic(id) {
  st.way = 'topics';
  if (picked.has(id)) picked.delete(id); else picked.add(id);
  applyPicks();
  draw();
}

/* ---------- history ---------- */
const STEPS = [1, 3, 6, 12, 24].map(o => o * 3600), BARS = 48;
const whenText = (ts, step) => new Date(ts * 1000).toLocaleString(LOCALE, { weekday: 'short', day: 'numeric', month: 'short', ...(step < 86400 ? { hour: 'numeric', minute: '2-digit' } : {}) });
/* Groups the points [ts, n] keeping the highest. null = nothing was measured then, which is not the same as zero. */
function groups(points, minimum, current) {
  const good = points.filter(p => p[1] !== null);
  if (!good.length) return { step: minimum, bars: [] };
  const from = good[0][0], step = STEPS.find(p => p >= minimum && (current - from) / p < BARS - 1) ?? 86400;
  const first = Math.floor(from / step), count = Math.max(12, Math.floor(current / step) - first + 1), start = Math.floor(current / step) - count + 1;
  const max = new Map;
  for (const [ts, n] of good) { const k = Math.floor(ts / step); max.set(k, Math.max(n, max.get(k) ?? 0)); }
  return { step, bars: Array.from({ length: count }, (_, i) => [(start + i) * step, max.get(start + i) ?? null]) };
}
function chart(name, current, points, minimum, cls, empty) {
  const { step, bars } = groups(points, minimum, Date.parse(S.updated) / 1000), top = Math.max(0, ...bars.map(b => b[1] ?? 0));
  const idle = bars.length ? T`Highest ${top}, since ${whenText(bars.find(b => b[1] !== null)[0], 86400)}` : empty;
  return `<div class="gr ${cls}"><p>${name}</p><p class="clock">${current ?? '?'}</p><div class="bars" role="img" aria-label="${T`${name}: now ${current ?? T`unknown`}. ${idle}`}">${bars.map(([ts, n]) => `<i data-q="${n === null ? T`No measurement` : n}, ${whenText(ts, step)}"><b class="${n === null ? 'missing' : n ? '' : 'zero'}" style="height:${n ? Math.max(8, n / top * 100) : 0}%"></b></i>`).join('')}</div><p class="m" data-idle="${idle}">${idle}</p></div>`;
}
const historyCharts = t => chart(T`Connected to you now`, t.peer, t.peer_history, 3600, 'yours', T`Counting starts now`)
  + chart(T`Complete copies online`, t.seeders, t.network_history.map(r => [r[0], r[1]]), 21600, '', T`No checks yet`)
  + chart(T`People waiting online`, t.waiting, t.network_history.map(r => [r[0], r[2]]), 21600, '', T`No checks yet`);
const peersText = n => n ? pl(n, 'connected', 'connected') : T`nobody connected`;

const CHECK = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5 6.5 11.5 12.5 5"/></svg>';
const ARROW = '<svg class="fr" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg>';
const makeButton = (what, t, setText, cls = 'b') => `<button class="${cls}" data-${what}="${esc(t.id)}" aria-label="${setText}, ${esc(t.name)}">${setText}</button>`;
const stop = t => halted() || t.stopped;
const release = (t, why) => `<span style="margin-right:12px">${why}</span>` + makeButton('conf', t, T`Let go`);
const actions = t => t.mine && st.conf === t.id ? makeButton('noconf', t, T`Cancel`, 'bq') + makeButton('gone', t, t.link ? T`Stop sharing` : T`Delete ${G(t.size - t.missing)}`, 'b d') : ({
  fresh: () => makeButton('no', t, T`Reject`, 'bq') + makeButton('yes', t, T`Approve`),
  later: () => `<span>${T`After saving`}</span>`,
  maybe: () => `<span>${T`Provisional`}</span>`,
  approved: () => `<span class="done">${CHECK}${isOn() ? T`Queued` : T`Waiting`}</span>` + makeButton('restore', t, T`Cancel`, 'bq'),
  mine: () => `<span>${t.link && t.lost ? T`Disk not connected` : t.link && t.missing ? T`Files changed` : stop(t) ? T`Stopped` : T`Shared, ${peersText(t.peer)}`}</span>`,
  arriving: () => '<span class="downloading"><span></span><i><i></i></i></span>',  // updateRow() fills in numbers and bar
  safe: () => release(t, T`Safe`),
  over: () => isChanged() ? `<span>${T`Does not fit`}</span>` : release(t, T`Does not fit`),
  leaving: () => `<span>${T`Letting go soon`}</span>`,
})[t.state]();

/* ---------- what is inside ---------- */
const inside = new Map;  // by id: null while it is asked, {} if it is not known
const sizeText = b => b >= 1e8 ? G(b) : b >= 1e6 ? `${Math.round(b / 1e6)} MB` : `${Math.ceil(b / 1e3)} KB`;
async function look(id) {
  inside.set(id, null);
  let found = {};
  try { const r = await fetch('/contents.json?id=' + encodeURIComponent(id)); if (r.ok) found = await r.json(); } catch { /* it stays unknown */ }
  inside.set(id, found); draw();
}
/* The biggest files are shown only if they say something: in a newspaper archive they are pages like all the others. */
function insideText(t) {
  const c = inside.get(t.id);
  if (!c?.files) return `<p class="m">${c ? T`The list of files is not available now` : T`Reading the list of files`}</p>`;
  const kinds = [...c.kinds.map(([k, n]) => `${n.toLocaleString(LOCALE)} ${esc(k)}`), ...(c.others && c.kinds.length ? [T`${c.others.toLocaleString(LOCALE)} of other kinds`] : [])];
  const all = c.files <= c.biggest.length, matter = all || sum(c.biggest, f => f[1]) > t.size / 10;
  return `<p>${T`Inside: ${pl(c.files, 'file', 'files')}`}${c.files > 1 && kinds.length ? `, ${kinds.join(', ')}` : ''}</p>${!matter ? '' : `${all ? '' : `<p class="m">${T`The biggest ones`}</p>`}<ul class="files">${c.biggest.map(([name, size]) => `<li>${esc(name)}<span>${sizeText(size)}</span></li>`).join('')}</ul>`}`;
}

/* ---------- pieces that stay the same, so they move instead of being redrawn ---------- */
const canAnimate = () => live && !dragging && !reducedMotion.matches;  // while dragging it answers at once, no fades
function setText(e, x, animated) {
  if (e._text === x) return;
  e._text = x; e.innerHTML = x;
  if (animated && canAnimate()) e.animate([{ opacity: 0, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }], { duration: 200, easing: EASE });
}
const rowsById = new Map, segments = new Map, list = $('#list'), queueBox = $('#queueBox'), segs = $('.segs'), bar = $('.bar');
function createRow(t) {
  const e = D.createElement('div');
  e.dataset.r = t.id;
  e.innerHTML = `${ARROW}<button class="name" data-go="${esc(t.id)}"><span></span><small></small></button><span class="copies"><span class="ticks" aria-hidden="true">${'<i></i>'.repeat(5)}<i class="you"></i></span><span></span></span><span class="wait"></span><span class="gb"></span><span class="acts"></span><div class="detail" hidden><div></div><div class="inside"></div><div class="history"></div><div class="cmd"></div></div>`;
  return e;
}
function updateRow(e, t, i) {
  const q = x => e.querySelector(x), isOpen = st.sel === t.id || st.conf === t.id;
  e.className = `row item ${t.state} ${isOpen ? 'open' : ''} ${st.conf === t.id ? 'conf' : ''} ${st.fromBar && st.hov === t.id ? 'lit' : ''}`;
  e.style.setProperty('--i', st.wave ? Math.min(i, 8) : 0);
  q('.name span').textContent = t.name;
  const why = ['fresh', 'maybe', 'later'].includes(t.state) && badge(t);
  setText(q('.name small'), esc(tr(t.collection)) + (why ? `<em class="pill${t.curated || t.cited || !t.waiting ? '' : ' wants'}">${why}</em>` : ''));
  q('.name').setAttribute('aria-expanded', isOpen);
  e.querySelectorAll('.ticks i:not(.you)').forEach((x, n) => { x.className = n < t.copies ? 'yes' : ''; });
  const you = q('.you');
  you.className = 'you' + (t.mine || t.state === 'approved' ? ' c' : '');
  you.style.setProperty('--p', t.share);
  q('.copies>span:last-child').textContent = pl(t.copies, 'copy', 'copies') + (t.percent === 100 ? ' ' + T`+ yours` : '');
  q('.wait').textContent = t.waiting;
  setText(q('.gb'), `${G(t.size)}<em>${pl(t.waiting, 'person waiting', 'people waiting')}</em>`);
  const acts = q('.acts'), h = actions(t);
  if (acts._text !== h) {
    const focused = acts.contains(D.activeElement);
    acts._text = h; acts.innerHTML = h;
    if (focused) acts.querySelector('button')?.focus();
  }
  const downloading = q('.downloading');
  if (downloading) {
    downloading.firstChild.textContent = stop(t) ? T`Stopped at ${t.percent}%` : t.speed ? `${t.percent}%, ${speedText(t.speed)}` : T`${t.percent}%, waiting`;
    downloading.style.setProperty('--p', t.share);
  }
  const d = q('.detail');
  d.hidden = !isOpen;
  if (isOpen && t.mine) {
    setText(d.querySelector('.history'), historyCharts(t));
    setText(d.querySelector('.cmd'), makeButton(t.stopped ? 'start' : 'stop', t, t.stopped ? T`Resume` : T`Stop`) + makeButton('conf', t, t.link ? T`Stop sharing` : T`Remove from disk`, 'bq'));
  }
  if (isOpen) { if (!inside.has(t.id)) look(t.id); setText(q('.inside'), insideText(t)); }
  if (isOpen) setText(d.firstChild, `${t.curated ? `<p>${esc(t.curated.why[COLUMN + 1] ?? t.curated.why[0])}</p><p class="m">${T`Chosen by ${esc(t.curated.by)}`}${t.curated.paper ? `, <a href="https://doi.org/${esc(encodeURI(t.curated.paper))}" target="_blank" rel="noreferrer">${T`read the study`}</a>` : ''}</p>` : ''}<p>${reasonText(t)}</p><p class="m">${t.file === t.name ? '' : esc(t.file) + ', '}<a href="${esc(t.page)}" target="_blank" rel="noreferrer">${T`open on ${esc(t.source)}`}</a></p>${t.cited ? `<p class="m"><a href="https://doi.org/${esc(encodeURI(t.cited[1]))}" target="_blank" rel="noreferrer">${T`Cited in other research: ${t.cited[0]}`}</a></p>` : ''}`);
}
function animateMoves(change) {
  const who = [...rowsById.values(), ...D.querySelectorAll('.below')].filter(e => !e._gone);
  const before = new Map(who.map(e => [e, e.getBoundingClientRect().top]));
  who.forEach(e => e._a?.cancel());
  change();
  if (!canAnimate()) return;
  for (const [e, y] of before) {
    if (!e.isConnected || e._gone) continue;
    const dy = y - e.getBoundingClientRect().top;
    if (Math.abs(dy) > .5) e._a = e.animate([{ transform: `translateY(${dy}px)` }, { transform: 'none' }], { duration: 260, easing: EASE });
  }
}
function remove(e) {
  if (!canAnimate()) return e.remove();
  const y = e.offsetTop, w = e.offsetWidth;
  e._gone = true; e.inert = true;
  Object.assign(e.style, { position: 'absolute', top: y + 'px', left: 0, width: w + 'px', zIndex: -1 });
  e.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 140, easing: EASE, fill: 'forwards' }).onfinish = () => e.remove();
}

/* ---------- drawing ---------- */
function drawDisk(v, alive) {
  // ponytail: to scale between the width of its name and 40%, otherwise the name or the handles would have no room; the number is always the real one
  const others = otherFiles(), part = others < GB ? 0 : Math.min(.4, Math.max(108 / $('.leg').clientWidth, others / S.space.total));
  $('#others').hidden = !part; $('#disk').style.setProperty('--o', part * 100 + '%');
  setText($('#others'), `<p>${T`Other files`}<b>${G(others)}</b></p>`);
  const total = diskSize(), L = bar.clientWidth, max = Math.floor(total / GB);
  let x = 0;
  for (const t of v) {
    let e = segments.get(t.id);
    const isNew = !e;
    if (isNew) {
      e = D.createElement('button');
      e.dataset.s = t.id; e.tabIndex = -1;
      e.innerHTML = '<i class="tr"></i><i class="pi"></i>';
      segs.append(e); segments.set(t.id, e);
    }
    e.className = `seg ${t.mine || t.state === 'approved' ? 'taken' : ''} ${t.state === 'over' || t.state === 'leaving' ? 'over' : ''} ${t.state === 'arriving' ? 'arriving' : ''} ${st.hov === t.id || st.sel === t.id ? 'lit' : ''}`;
    e.style.cssText = `left:${x / total * 100}%;width:${t.size / total * 100}%;--p:${t.share};--x:${Math.round(-x / total * L) % 8}px`;
    e.setAttribute('aria-label', `${t.name}, ${G(t.size)}`);
    x += t.size;
    if (isNew && canAnimate()) e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, easing: EASE });
  }
  for (const [id, e] of segments) {
    if (alive.has(id)) continue;
    segments.delete(id); e.disabled = true;
    if (canAnimate()) e.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 120, fill: 'forwards' }).onfinish = () => e.remove();
    else e.remove();
  }
  const xt = Math.max(0, Math.min(1, st.tot * GB / total)), hT = $('#hTot');
  $('#mTot').style.left = xt * 100 + '%'; $('.reserve').style.width = (1 - xt) * 100 + '%';
  hT.max = max;
  if (!dragging) hT.value = st.tot;
  hT.setAttribute('aria-valuetext', st.tot + ' GB');
  const et = $('#eTot'), el = $('#eFree');
  et.innerHTML = T`<span class="long">Lastcopy up to </span><b>${st.tot} GB</b>`;
  el.innerHTML = `<b>${Math.max(0, wholeGB(total) - st.tot)} GB</b> ${T`free`}`;
  const start = L - el.offsetWidth;
  el.style.left = start + 'px';
  et.style.left = Math.max(0, Math.min(xt * L, start - 12) - et.offsetWidth) + 'px';
}
function drawRows(box, v) {
  let before = null;
  v.forEach((t, i) => {
    let e = rowsById.get(t.id);
    const isNew = !e;
    if (isNew) rowsById.set(t.id, e = createRow(t));
    const place = before ? before.nextElementSibling : box.firstElementChild;
    if (place !== e) box.insertBefore(e, place);
    updateRow(e, t, i);
    before = e;
    if (isNew && canAnimate()) e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, delay: 60, easing: EASE, fill: 'backwards' });
  });
}
/* Three lists: on the disk, to approve, still to arrive. Each shows a few rows, and the queue starts closed. */
const inQueue = t => t.state === 'approved' || t.state === 'arriving';
const LISTS = { list: t => t.mine && !inQueue(t), fresh: t => !t.mine && !inQueue(t), queue: inQueue };
const ROWS = [5, 10, 25, 50, 100], FIRST_ROWS = { leaving: 0, over: 0, safe: 0, arriving: 1 };
const extra = { list: 0, fresh: 0, queue: 0 };
let rowsMax = 10;
try { rowsMax = ROWS.find(n => n === +localStorage.getItem('rows')) ?? rowsMax; } catch { /* storage is off: the starting value stays */ }
/* Search and filters on your archives, when they are more than a glance. A filter with nothing inside does not appear. */
const FEW = 10, finder = { search: '', kind: '' };
const KINDS = [['release', T`To let go`, t => ['safe', 'over', 'leaving'].includes(t.state)], ['queue', T`In the queue`, inQueue],
  ['trouble', T`With problems`, t => t.lost || t.damaged && t.missing > 0 || t.link && t.missing > 0]];
const finding = () => !!(finder.search.trim() || finder.kind);
function findable(v) {
  const words = fold(finder.search).split(/\s+/).filter(Boolean);
  return v.filter(t => words.every(w => fold([t.name, t.file, tr(t.collection), t.source].join(' ')).includes(w)));
}
const chosen = v => findable(v).filter(KINDS.find(([id]) => id === finder.kind)?.[2] ?? (() => true));
/* The numbers next to the filters follow the search, like those of the topics. */
function drawFinder(v) {
  const named = findable(v), kinds = KINDS.map(([id, name, is]) => [id, name, named.filter(is).length]).filter(([id, , n]) => n || id === finder.kind);
  const found = chosen(v);
  $('#finder').hidden = isFirst() || (v.length <= FEW && !finding());
  const e = $('#kinds'), focused = e.contains(D.activeElement) ? D.activeElement.dataset.kind : null;
  setText(e, kinds.length ? [['', T`All archives`, named.length], ...kinds].map(([id, name, n]) => `<button data-kind="${id}" aria-pressed="${finder.kind === id}">${name}<span>${n}</span></button>`).join('') : '');
  if (focused !== null) e.querySelector(`[data-kind="${focused}"]`)?.focus();
  e.hidden = !kinds.length;
  const typed = finder.search.trim();  // a filter alone already has its number
  $('#lfound').hidden = !typed;
  setText($('#lfound'), typed ? `${found.length ? `${pl(found.length, 'archive found', 'archives found')}, ${G(sum(found))}` : T`No archive of yours matches`}<button class="bq" data-lclear>${T`Clear filters`}</button>` : '');
  return found;
}
/* Whoever looks for something wants to see it: the queue opens if it is there. */
function applyFinder(changes) {
  Object.assign(finder, changes); Object.assign(extra, { list: 0, fresh: 0, queue: 0 });
  if (finding() && findable(entries()).some(inQueue)) queueBox.open = true;
  draw();
}
/* A row asked for from elsewhere is never hidden by a filter. */
function bring(id) { if (finding() && !chosen(entries()).some(t => t.id === id)) clearFinder(); }
function clearFinder() { $('#lq').value = ''; Object.assign(finder, { search: '', kind: '' }); }
/* The first n rows: those that need an answer come before the others, then the downloads. The open one is always there. */
function shorten(v, n, open) {
  const order = t => FIRST_ROWS[t.state] ?? 2;
  return [...v].sort((a, b) => order(a) - order(b)).filter((t, i) => i < n || t.id === open);
}
function drawList(v) {
  const first = isFirst(), found = drawFinder(v), all = Object.fromEntries(Object.entries(LISTS).map(([k, is]) => [k, found.filter(is)]));
  const shown = Object.fromEntries(Object.entries(all).map(([k, l]) => [k, k === 'queue' && !queueBox.open ? [] : shorten(l, first ? PEEK : rowsMax + extra[k], st.sel)]));
  const alive = new Set(Object.values(shown).flat().map(t => t.id));
  animateMoves(() => {
    for (const [id, e] of rowsById) if (!alive.has(id)) { rowsById.delete(id); remove(e); }
    for (const [k, l] of Object.entries(shown)) drawRows($('#' + k), l);
    for (const [k, l] of Object.entries(all)) {
      const b = $(`[data-rows=${k}]`), left = l.length - shown[k].length;
      b.hidden = first || (left <= 0 && !extra[k]);
      b.textContent = left > 0 ? T`Show ${Math.min(rowsMax, left)} more` : T`Show fewer`;
    }
    $('#freshName').hidden = first || !all.fresh.length || !all.list.length;
    queueBox.hidden = !all.queue.length;
    $('.heading').hidden = first || (v.length > 0 && all.queue.length === found.length);
    $('#actsHead').textContent = all.fresh.length ? T`Your choice` : T`Status`;
    $('#queueCount').textContent = `${pl(all.queue.length, 'archive', 'archives')}, ${G(sum(all.queue))}`;
    $('#queueWhy').textContent = queueText(all.queue);
    $('#rowsLabel').hidden = first || Object.values(all).every(l => l.length <= ROWS[0]);
    const empty = list.querySelector('.empty');
    if (!v.length && !empty) list.insertAdjacentHTML('beforeend', '<p class="empty">' + T`No archive fits in this space` + '</p>');
    else if (v.length) empty?.remove();
    const rf = S.rejected;
    setText($('#rejectedList'), rf.length ? `<button class="bq" data-rejected aria-expanded="${st.rejectedList}">${pl(rf.length, 'rejected', 'rejected')}</button>${st.rejectedList ? `<ul>${rf.map(t => `<li>${esc(t.name)}${makeButton('restore', t, T`Put back among the choices`, 'bq')}</li>`).join('')}</ul>` : ''}` : '');
  });
}
/* A dataset with recognizable people. What is inside, who withdrew it if somebody did, and where it is written: said once for each, then it is the user's choice. */
const notice = (w, id) => `<p class="m">${!w.by ? '' : w.when ? T`Withdrawn by ${esc(w.by)} in ${w.when}.` : T`Withdrawn by ${esc(w.by)}.`} ${esc(w.why[Math.max(0, COLUMN + 1)])} <a href="${esc(w.source)}" target="_blank" rel="noreferrer">${T`Read the source`}</a></p><span class="mineActs"><button class="bq" data-unread>${T`Cancel`}</button><button class="b" data-read="${esc(id)}">${T`Choose it anyway`}</button></span>`;
const peopleRow = t => `<li><a href="${esc(t.page)}" target="_blank" rel="noreferrer">${esc(t.name)}</a><span>${G(t.size)}${!t.seeders ? '' : st.notice === t.id ? '' : makeButton('take', t, T`Choose`, 'bq')}</span></li>${st.notice === t.id ? `<li class="notice">${notice(t.people, t.id)}</li>` : ''}`;
function drawBelow() {
  const excluded = S.candidates.filter(t => t.seeders === 1 && t.size > maximum() * GB).length;
  const explain = { tot: T`The most it can use`, free: T`Below this, downloads stop`,
    max: excluded ? pl(excluded, 'archive with only one copy is left out', 'archives with only one copy are left out') : T`None with a single copy is left out` };
  Object.keys(FIELDS).forEach((k, n) => {
    const i = $(`[data-k=${k}]`), p = $('#p' + k);
    i.disabled = freeSpace() === null;
    if (i !== D.activeElement || i._leave) i.value = values()[n];
    i._leave = false;
    p.textContent = st.hints[k] || explain[k];
    p.classList.toggle('warn', !!st.hints[k]);
  });
  $('#part').hidden = freeSpace() === null || defaults().every((x, i) => x === values()[i]);
  $('#watched').textContent = S.watched;
  $('#copies').textContent = S.last_backup ? new Date(S.last_backup).toLocaleDateString(LOCALE, { day: 'numeric', month: 'long' }) : T`None`;
  [$('#verifiedCount').textContent, $('#verifiedNote').textContent] = verifiedFiles(S.kept.filter(t => t.completed));
  [$('#outsideValue').textContent, $('#outsideNote').textContent] = reachability(S.from_outside);
  $('#let').textContent = S.next_reading ? T`One every ${S.preferences.reading_hours} hours, the next after ${clock(S.next_reading)}` : T`One every ${S.preferences.reading_hours} hours`;
  $('#letn').textContent = S.provisional ? T`${S.readings} of ${5}` : S.readings;
  const left = nextMove()?.left;
  const groups = [[T`Waiting for space`, T`The next rare archive, too big for now`, left ? [left] : []], [T`No complete copies`, T`They cannot be downloaded`, S.without_seeders], [T`Recognizable people`, T`Faces and videos of real people: never proposed, you can choose them`, S.people], [T`Too big`, T`A single copy, but over the limit you chose`, S.too_large],
    [T`Released`, T`Proposed again if they become rare, except those you removed`, S.released], [T`Given up`, T`Download stuck for ${pl(S.preferences.max_stall_days, 'day', 'days')} or bigger than expected`, S.given_up]];
  setText($('#lists'), groups.filter(g => g[2].length).map(([name, below, l]) => `<details class="group"${l === S.people && st.notice ? ' open' : ''}><summary class="field"><div><h2>${name}</h2><p class="m">${below}</p></div><span class="val">${l.length}</span>${ARROW}</summary><ul>${l.map(t => l === S.people ? peopleRow(t) : `<li><a href="${esc(t.page)}" target="_blank" rel="noreferrer">${esc(t.name)}</a><span>${G(t.size)}${l === S.released || l === S.given_up ? makeButton('reconsider', t, T`Put back`, 'bq') : ''}</span></li>`).join('')}</ul></details>`).join('')
    + (S.uploaded_total ? `<div class="field"><div><h2>${T`Uploaded`}</h2><p class="m">${T`Data given to others so far`}</p></div><span class="val">${G(S.uploaded_total)}</span></div>` : ''));
}
/* ---------- sources and modes ---------- */
let F = null, A = [];                            // the catalog and the topics sent by the server
const OTHER = 'other';
const filterState = { search: '', all: false, count: 12, topic: '', site: '', rare: false };
const MODES = { '': T`Like the others`, rare: T`Rarest`, wanted: T`Most wanted`, many: T`Smallest first`, efficient: T`Most useful per GB`, cited: T`Useful to research`, hard: T`Hard to make again`, mix: T`A mix` };
const LINK = /(academictorrents\.com\/collection|sciop\.net\/datasets)\/./i;
const fold = x => x.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
const rarityText = f => f.rare === null ? T`Not counted yet` : f.rare ? (f.rare_gb ? `${pl(f.rare, 'rare', 'rare')}, ${f.rare_gb.toLocaleString(LOCALE)} GB` : T`${pl(f.rare, 'rare', 'rare')}, less than 0.1 GB`) : T`None rare`;
const topicName = id => tr(A.find(a => a.id === id)?.name ?? 'Other') ?? T`Other`;
const topicsOf = f => f.topics.length ? f.topics : [OTHER];
/* Once per catalog: the text to search in, without accents and with the topic names. */
const prepare = l => l.map(f => ({ ...f, _name: fold(`${f.name} ${f.title}`), _text: fold([f.name, f.title, f.description, f.site, ...topicsOf(f).map(topicName)].join(' ')) }));
function source(f) {
  const id = esc(f.id), name = esc(f.name);
  return `<div class="source"><div>${f.enabled ? `<input class="namef" data-fname="${id}" value="${name}" maxlength="80" aria-label="${T`Name of ${name}`}">` : `<p><b style="font-weight:500">${name}</b></p>`}<p class="m"><a href="${esc(f.link)}" target="_blank" rel="noreferrer">${esc(f.site)}</a>, ${topicsOf(f).map(a => esc(topicName(a))).join(', ')}</p>${f.description || f.title !== f.name ? `<p class="m" title="${esc(f.description || f.title)}">${esc(f.description || f.title)}</p>` : ''}</div><span class="r">${rarityText(f)}</span>`
    + (f.enabled ? `<select data-fpriority="${id}" aria-label="${T`What to take first from ${name}`}">${Object.entries(MODES).map(([k, v]) => `<option value="${k}"${k === f.priority ? ' selected' : ''}>${v}</option>`).join('')}</select>` : '<span></span>')
    + `<button class="sw" role="switch" data-source="${id}" aria-checked="${f.enabled}" aria-label="${name}"${f.blocked ? ' disabled' : ''}></button></div>`;
}
/* All the filters except the topic: so next to each topic is how many you would find. */
function filtered(words) {
  return F.filter(f => (filterState.all || f.enabled) && (!filterState.site || f.site === filterState.site) && (!filterState.rare || f.rare > 0) && words.every(p => f._text.includes(p)));
}
function drawTopics(base) {
  const count = new Map;
  for (const f of base) for (const a of topicsOf(f)) count.set(a, (count.get(a) ?? 0) + 1);
  const chip = (id, name, n) => `<button data-topicbar="${id}" aria-pressed="${filterState.topic === id}"${n || filterState.topic === id ? '' : ' disabled'}>${esc(name)}<span>${n}</span></button>`;
  const e = $('#topicbar'), focused = e.contains(D.activeElement) ? D.activeElement.dataset.topicbar : null;
  setText(e, chip('', T`All topics`, base.length) + [...A, { id: OTHER, name: T`Other` }].map(a => chip(a.id, tr(a.name), count.get(a.id) ?? 0)).join(''));
  if (focused !== null) e.querySelector(`[data-topicbar="${focused}"]`)?.focus();
}
function drawSources() {
  if (!F) return;
  drawPicks();
  const link = LINK.test(filterState.search), words = link ? [] : fold(filterState.search).split(/\s+/).filter(Boolean);
  const base = filtered(words), inName = f => words.length && words.every(p => f._name.includes(p));
  const found = base.filter(f => !filterState.topic || topicsOf(f).includes(filterState.topic))
    .sort((a, b) => inName(b) - inName(a) || (b.rare ?? -1) - (a.rare ?? -1) || a.name.localeCompare(b.name));
  const filters = words.length || filterState.topic || filterState.site || filterState.rare;
  D.querySelectorAll('.fn').forEach(e => { e.textContent = T`${F.filter(f => f.enabled).length} of ${F.length} on`; });
  $('[data-add]').hidden = $('#rights').hidden = !link;
  $('#topicbar').hidden = $('.filters').hidden = link;
  drawTopics(base);
  D.querySelectorAll('[data-fall]').forEach(b => b.setAttribute('aria-pressed', !!b.dataset.fall === filterState.all));
  $('#fsite').value = filterState.site; $('#frare').checked = filterState.rare;
  setText($('#found'), link || !filters ? '' : `${pl(found.length, 'source found', 'sources found')}<button class="bq" data-fclear>${T`Clear filters`}</button>`);
  $('#found').hidden = link || !filters;
  const focused = D.activeElement?.closest?.('#flista') && D.activeElement.dataset;
  setText($('#flista'), link ? `<p class="empty">${T`Press Add to turn on this source`}</p>` : found.length ? found.slice(0, filterState.count).map(source).join('')
    : `<p class="empty">${filterState.all ? T`No sources with these filters` : T`No sources that are on match these filters. Press All to search the others too`}</p>`);
  if (focused) [...D.querySelectorAll('#flista [data-source],#flista [data-fpriority]')].find(e => (focused.source && e.dataset.source === focused.source) || (focused.fpriority && e.dataset.fpriority === focused.fpriority))?.focus();
  const more = $('[data-fmore]');
  more.hidden = link || found.length <= filterState.count;
  more.textContent = T`Show ${Math.min(24, found.length - filterState.count)} more`;
}
/* Whoever searches or picks a filter wants to see the whole catalog. "On" remains a deliberate choice. */
function applyFilter(changes) {
  const clean = !filterState.search && !filterState.topic && !filterState.site && !filterState.rare;
  Object.assign(filterState, { count: 12 }, clean ? { all: true } : {}, changes);
  drawSources();
}
async function loadSources() {
  try {
    const [f, a] = await Promise.all(['/sources.json', '/topics.json'].map(x => fetch(x)));
    if (!f.ok || !a.ok) return;
    A = await a.json(); F = prepare((await f.json()).map(translated));
    setText($('#fsite'), `<option value="">${T`All sites`}</option>` + [...new Set(F.map(x => x.site))].sort().map(x => `<option>${esc(x)}</option>`).join(''));
    drawSources();
    if (S && choosing()) drawFirst(entries());  // Next waits for at least one source
  } catch { /* refresh() reports it if Lastcopy is off */ }
}
const RULES = [
  [T`Speed and hours`, T`How much bandwidth it can use`, [['upload_day', T`Upload by day`, T`How much it can send`, 'KB/s'], ['upload_night', T`Upload at night`, T`How much it can send`, 'KB/s'],
    ['night_from', T`Night starts at`, T`From 0 to 23`, T`h`], ['night_to', T`Night ends at`, T`From 0 to 24`, T`h`],
    ['download', T`Download`, T`0 means no limit`, 'KB/s'], ['max_peers', T`Connected people`, T`At most, in total`, '']]],
  [T`Rules`, T`What is rare and when it is safe`, [['rare_up_to', T`Rare up to`, T`Complete copies online`, T`copies`], ['safe_copies', T`Safe with`, T`Other complete copies, besides yours`, T`copies`],
    ['safe_days', T`For how long`, T`Days in a row with those copies`, T`days`], ['min_keep_days', T`Keep it at least`, T`Before proposing to let it go`, T`days`],
    ['max_stall_days', T`Give up after`, T`If a download makes no progress`, T`days`], ['reading_hours', T`Check the sources every`, T`More often, fresher data`, T`h`, [3, 6, 12]],
    ['verify_days', T`Check the files every`, T`0 means never`, T`days`]]]];
queueBox.addEventListener('toggle', draw);
queueBox.querySelector('summary').insertAdjacentHTML('beforeend', ARROW);
$('#rowsMax').innerHTML = ROWS.map(n => `<option${n === rowsMax ? ' selected' : ''}>${n}</option>`).join('');
$('#rowsMax').addEventListener('change', e => {
  e.stopPropagation();
  rowsMax = +e.target.value; Object.keys(extra).forEach(k => { extra[k] = 0; });
  try { localStorage.setItem('rows', rowsMax); } catch { /* it lasts until the page is closed */ }
  draw();
});
/* On a computer the list of sources is always open. */
const phone = matchMedia('(max-width:860px)'), foldSources = () => { $('#fold').open = !phone.matches; };
$('#fold summary').insertAdjacentHTML('beforeend', ARROW); phone.addEventListener('change', foldSources); foldSources();
$('#rules').innerHTML = RULES.map(([name, below, entries]) => `<details class="group"><summary class="field"><div><h2>${name}</h2><p class="m">${below}</p></div>${ARROW}</summary>${entries.map(([k, n, s, u, choices]) =>
  `<div class="field"><div><h2 id="r-${k}">${n}</h2><p class="m">${s}</p></div><label>${choices ? `<select data-p="${k}" aria-labelledby="r-${k}">${choices.map(x => `<option>${x}</option>`).join('')}</select>` : `<input inputmode="numeric" data-p="${k}" aria-labelledby="r-${k}">`}${u}</label></div>`).join('')}</details>`).join('');
function drawPreferences() {
  const p = S.preferences;
  $('#psc').textContent = { rare: T`The ones with a single copy`, wanted: T`The ones with the most people waiting`, many: T`The smallest, to have many`, efficient: T`Few copies, many waiting and small size`, cited: T`The ones most cited by other research, then the rarest`, hard: T`Chosen by hand, then the rarest`, mix: T`A little from each list` }[p.priority];
  $('#pse').textContent = { needed: T`Until there are ${p.safe_copies} other copies for ${pl(p.safe_days, 'day', 'days')}`, always: T`It never proposes letting them go`, goal: T`Up to ${goalTimes()} times its size` }[p.seed];
  for (const e of D.querySelectorAll('[data-p]')) if (e !== D.activeElement || e.tagName === 'SELECT') e.value = e.dataset.p === 'goal' ? goalTimes() : p[e.dataset.p];
  for (const e of D.querySelectorAll('[data-psw]')) e.setAttribute('aria-checked', p[e.dataset.psw]);
  for (const e of D.querySelectorAll('[data-ob]')) e.hidden = p.seed !== 'goal';
}
/* ---------- the program that downloads and shares ---------- */
const PROGRAMS = { transmission: ['Transmission', 9091], qbittorrent: ['qBittorrent', 8080] };
$('#engine summary').insertAdjacentHTML('beforeend', ARROW);
let engineShown = '';
/* Paths and addresses are shown only after the password. The browser asks for it, and then sends it by itself. */
const SHOW = () => `<button class="b" data-show>${T`Show`}</button>`;
function drawEngine() {
  const m = S.engine;
  $('#engine').hidden = !m;
  if (!m) return;
  const name = PROGRAMS[m.program]?.[0], locked = S.engine_locked, key = JSON.stringify([m, locked, S.locked]);
  if (key === engineShown) return;  // the form is not wiped while somebody is writing in it
  engineShown = key;
  $('#engineNow').textContent = m.doing ? T`One moment, it takes a few minutes` : { own: T`Lastcopy's own Transmission`, app: m.address ? T`Your ${name}, at ${m.address}` : T`Your ${name}`, none: T`None yet: nothing is downloaded or shared` }[m.kind];
  const row = (h, p, button) => `<div class="field"><div><h2>${h}</h2><p class="m">${p}</p></div>${button}</div>`;
  const button = (action, text) => `<button class="b" data-engine="${action}"${locked ? ' disabled' : ''}>${text}</button>`;
  const field = (k, h, p, value, more = '') => `<div class="field wide"><div><h2 id="e-${k}">${h}</h2><p class="m">${p}</p></div><label><input class="typed" name="${k}" value="${esc(value)}" aria-labelledby="e-${k}" autocomplete="off" spellcheck="false" ${more}></label></div>`;
  const keeps = T`It is keeping archives: let them go first.`;
  const form = S.locked ? row(T`Your program`, T`Transmission 4 or qBittorrent 5, or later`, SHOW()) : `<form id="engineForm">
    <div class="field"><div><h2 id="e-program">${T`Your program`}</h2><p class="m">${T`Transmission 4 or qBittorrent 5, or later`}</p></div><select name="program" aria-labelledby="e-program">${Object.entries(PROGRAMS).map(([k, [n]]) => `<option value="${k}"${k === m.program ? ' selected' : ''}>${n}</option>`).join('')}</select></div>`
    + field('address', T`Address`, T`The one of its web page`, m.address, 'required placeholder="127.0.0.1:9091"') + field('user', T`User`, T`Empty if it does not ask`, m.user)
    + field('password', T`Password`, m.kind === 'app' ? T`Empty: it stays the same` : T`It stays on this machine`, '', 'type="password"') + field('folder', T`Lastcopy's folder`, T`As your program sees it. It must be able to write there`, m.folder)
    + `<div class="field wide"><div><p class="m">${T`Lastcopy touches only its own torrents. Its VPN and speed limits do not apply here: those of your program do.`}</p></div><button class="b p">${T`Try and connect`}</button></div></form>`;
  $('#engineBody').innerHTML = m.doing ? '' : (m.error && (m.error !== 'busy' || locked) ? `<div class="field"><p class="why">${m.error === 'busy' ? keeps : T`It did not work, and nothing was changed. The reason is in: journalctl -u lastcopy-transmission`}</p></div>` : '')
    + (m.kind === 'own' ? row(T`Lastcopy's own Transmission`, locked ? keeps : T`Remove it to connect your own program`, button('remove', T`Remove`))
      : m.kind === 'app' ? row(T`Your ${name}`, locked ? keeps : T`Its own torrents stay as they are`, button('disconnect', T`Disconnect`)) + form
        : row(T`Set it up for me`, T`A Transmission only for Lastcopy`, button('add', T`Add`)) + form);
}
function openEngine() {
  $('#engine').open = true;
  $('#engine').scrollIntoView({ block: 'start', behavior: reducedMotion.matches ? 'auto' : 'smooth' });
}
D.addEventListener('submit', e => {
  if (e.target.id !== 'engineForm') return;
  e.preventDefault();
  say(T`Asking your program`);
  send({ action: 'engine_connect', ...Object.fromEntries(new FormData(e.target)) }, say);
});
D.addEventListener('change', e => {
  if (e.target.form?.id === 'engineForm' && e.target.name === 'program') e.target.form.elements.address.placeholder = `127.0.0.1:${PROGRAMS[e.target.value][1]}`;
});
function setPreference(changes, revert) {
  const before = S.preferences;
  S = { ...S, preferences: { ...before, ...changes } };
  const asText = c => Object.fromEntries(Object.entries(c).map(([k, v]) => [k, v === true ? 'yes' : v === false ? 'no' : v]));
  send({ action: 'preferences', ...asText(changes) }, x => say(revert ?? x, revert ? () => setPreference(Object.fromEntries(Object.keys(changes).map(k => [k, before[k]]))) : null));
  draw();
}
function changeSource(id, changes, data) {
  F = prepare(F.map(f => f.id === id ? { ...f, ...changes } : f));
  send({ id, ...data }, say);
  drawSources();
}
D.addEventListener('input', e => {
  if (e.target.id === 'fq') applyFilter({ search: e.target.value });
  if (e.target.id === 'lq') applyFinder({ search: e.target.value });
});
D.addEventListener('change', e => {
  const { p, fpriority, fname } = e.target.dataset, v = e.target.value;
  if (e.target.id === 'fsite') { applyFilter({ site: v }); return; }
  if (e.target.id === 'frare') { applyFilter({ rare: e.target.checked }); return; }
  if (fname) { changeSource(fname, { name: v.trim() || F.find(f => f.id === fname).title }, { action: 'source_name', name: v }); return; }
  if (fpriority) changeSource(fpriority, { priority: v }, { action: 'source_priority', priority: v });
  else if (p === 'goal') {
    const n = +v.trim().replace(',', '.');
    if (n > 0 && n <= 100) setPreference({ goal: Math.round(n * 100) / 100 }); else { say(T`Enter a number between 0.1 and 100`); e.target.value = goalTimes(); }
  } else if (p === 'priority' || p === 'seed' || p === 'language') setPreference({ [p]: v });
  else if (p) {  // all the others are whole numbers: the server checks the limits
    if (/^\d{1,6}$/.test(v.trim())) setPreference({ [p]: +v }); else { say(T`Enter a whole number`); e.target.value = S.preferences[p]; }
  }
});
D.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.id === 'fq' && LINK.test(filterState.search)) addSource(); });
function addSource() {
  say(T`Checking the source`);
  send({ action: 'add_source', link: filterState.search }, x => { $('#fq').value = ''; Object.assign(filterState, { search: '', topic: '', site: '', rare: false, all: false }); drawSources(); say(x); });
}
function sourceClick(d) {
  if (d.pick) { pickTopic(d.pick); return true; }
  if (d.engine) { send({ action: 'engine_' + d.engine }, say); return true; }
  if ('begin' in d) { begin(); return true; }
  if ('change' in d) { st.edit = true; st.step = 0; draw(); return true; }
  if (d.auto) { st.auto = d.auto === 'yes'; draw(); return true; }
  if (d.step) { goStep(st.step + +d.step); return true; }
  if (d.order) { S = { ...S, preferences: { ...S.preferences, priority: d.order } }; send({ action: 'preferences', priority: d.order }, () => {}); draw(); return true; }
  if (d.preset) { st.tot = +d.preset; fitMax(); draw(); return true; }
  if (d.way) { if (d.way === 'hand') { Object.assign(filterState, { all: true, count: 12 }); $('#fold').open = true; } st.way = d.way; applyPicks(); draw(); return true; }
  if ('add' in d) addSource();
  else if ('fall' in d) Object.assign(filterState, { all: !!d.fall, count: 12 });
  else if ('topicbar' in d) applyFilter({ topic: filterState.topic === d.topicbar ? '' : d.topicbar });
  else if ('fclear' in d) { $('#fq').value = ''; Object.assign(filterState, { search: '', topic: '', site: '', rare: false, count: 12 }); $('#fq').focus(); }
  else if ('kind' in d) { applyFinder({ kind: finder.kind === d.kind ? '' : d.kind }); return true; }
  else if ('lclear' in d) { clearFinder(); draw(); $('#lq').focus(); return true; }
  else if ('fmore' in d) filterState.count += 24;
  else if ('prefreset' in d) send({ action: 'reset_preferences' }, say);
  else if (d.source) { const enabled = !F.find(f => f.id === d.source).enabled; changeSource(d.source, { enabled }, { action: 'source', enabled: enabled ? 'yes' : 'no' }); }
  else if (d.psw) st.auto = null, setPreference({ [d.psw]: !S.preferences[d.psw] }, d.psw === 'automatic' && !S.preferences.automatic ? T`Now it downloads and lets go by itself` : undefined);
  else return false;
  drawSources();
  return true;
}
function drawSaveBar(v) {
  const e = $('#save'), c = isChanged() && !choosing();  // on the first screen Start saves everything
  if (c) {
    const gone = v.filter(t => t.state === 'over').map(t => t.name), newOnes = v.filter(t => !t.mine);
    e.querySelector('p').textContent = gone.length
      ? T`These do not fit: ${gone.join(', ')}. Nothing is deleted without your OK`
      : newOnes.length ? T`With these values: ${pl(newOnes.length, 'archive', 'archives')}, ${wholeGB(sum(newOnes))} GB`
        : S.kept.length ? T`The archives stay where they are` : T`No archive fits`;
  }
  e.classList.toggle('up', c); e.inert = !c;
}
function draw() {
  if (!S) return;
  D.body.dataset.step = choosing() ? st.step : '';  // before the bar is measured
  const v = entries(), now = entries(false), trying = isChanged(), alive = new Set(v.map(t => t.id)), [h, hs, move] = title(now), dead = freeSpace() === null;
  $('#P').hidden = false;
  D.body.classList.toggle('live', live && !dragging);
  bar.parentElement.classList.toggle('moved', live && !dragging);
  const [sx, sc] = S.paused ? [T`Paused`, ''] : { active: [T`VPN on`, 'ok'], 'no VPN': [T`On, without VPN`, 'ok'], inactive: [T`Downloads off`, 'no'], 'your app': [T`On, with your program`, 'ok'] }[S.vpn] || [T`Only watching`, ''];
  $('#state').textContent = sx; $('#state').className = 'state ' + sc;
  $('#paused').textContent = S.paused ? T`Resume` : T`Pause`;
  drawFace(now);
  setText($('#h'), esc(h), true); setText($('#hs'), esc(hs), !now.some(t => t.state === 'arriving'));
  $('#all').classList.toggle('gone', S.paused || now.filter(t => t.state === 'fresh').length < 2);
  $('#all').disabled = $('#next').disabled = trying;
  $('#next').hidden = !move?.press; $('#next').textContent = move?.press ?? ''; $('#all').hidden = !!move?.press;
  const trouble = !S.responding ? T`Lastcopy is not responding: this data may be old`
    : dead ? T`The disk is not responding: downloads and sharing are stopped, and the space cannot be changed`
    : S.disk_errors ? T`The disk has recorded errors: it may be failing. Check it and keep a copy of what you need` : S.error ? T`Problem: ${S.error.split('; ').map(translateServer).join('; ')}` : '';
  $('#trouble').textContent = trouble; $('#trouble').hidden = !trouble;
  $('#disk').hidden = dead;
  if (!dead) { const w = v.filter(t => !t.link); drawDisk(w, new Set(w.map(t => t.id))); legend(w); }
  drawFirst(v); drawPicks(); drawImpact();
  drawList(v);
  drawBelow();
  drawPreferences();
  drawEngine();
  drawSaveBar(v);
  st.wave = false;
}
/* Above the bar: the archive pointed at, right above its block. */
function legend(v = entries().filter(t => !t.link)) {
  if (freeSpace() === null) return;
  const pointed = st.fromBar && v.find(t => t.id === st.hov), e = $('#l1'), block = pointed && segments.get(pointed.id);
  e.hidden = !block;
  if (!block) return;
  e.innerHTML = `<b>${esc(pointed.name)}</b>, ${G(pointed.size)}`;
  const row = e.parentElement, x = bar.getBoundingClientRect().left - row.getBoundingClientRect().left + parseFloat(block.style.left) / 100 * bar.clientWidth;
  e.style.left = Math.max(0, Math.min(x, row.clientWidth - e.offsetWidth)) + 'px';
}

/* ---------- messages at the bottom ---------- */
function say(x, revert) {
  const e = $('#toast');
  clearTimeout(timer); toast = revert;
  e.querySelector('p').textContent = x;
  e.querySelector('button').hidden = !revert;
  e.classList.add('up'); e.inert = false;
  const close = () => { if (e.matches(':hover,:focus-within')) timer = setTimeout(close, 1500); else hush(); };
  timer = setTimeout(close, revert ? 6000 : 3500);
}
function hush() {
  clearTimeout(timer); toast = null;
  $('#toast').classList.remove('up'); $('#toast').inert = true;
}

/* ---------- server ---------- */
const fieldsInGB = c => Object.values(FIELDS).map(n => Math.round(c[n] / GB)), defaults = () => fieldsInGB(S.settings.defaults);
function setFields(v) { [st.tot, st.free, st.max] = v; st.hints = {}; }
// Transmission counts a few bytes more than SciOp: without this it would start from -1%.
const clampMissing = l => l.map(t => ({ ...t, missing: Math.min(t.missing, t.size) }));
function accept(s, force) {
  const keep = S && isChanged() && !force;  // do not throw away the changes being tried
  S = { ...s, kept: clampMissing(s.kept), responding: true };
  st.saved = fieldsInGB(s.settings.values);
  if (!keep) setFields(st.saved);
}
let queue = Promise.resolve(), inFlight = 0, frame = 0;
async function refresh() {
  const ticket = ++frame;
  try {
    const r = await fetch('/state.json');
    if (!r.ok) throw Error(r.status);
    const s = await r.json();
    if (ticket !== frame || inFlight || dragging) return;
    accept(s);
  } catch {
    if (ticket !== frame) return;
    if (!S) { $('#P').hidden = false; $('#h').textContent = T`Lastcopy is not responding`; $('#hs').textContent = T`I will try again in a minute.`; $('#face').innerHTML = dodo(0); return; }
    S = { ...S, responding: false };
  }
  draw();
}
/* One command at a time. In the end the state the server answers with always counts. */
const GROUP = 300;  // archives in one request: the server refuses longer ones
async function post(data) {
  try {
    const x = await fetch('/command', { method: 'POST', body: new URLSearchParams(data) });
    if (x.status === 401) return { locked: true, problem: T`The password is needed, nothing was changed` };
    return { r: await x.json() };
  } catch { return { problem: T`Lastcopy is not responding, nothing was changed` }; }
}
/* Many archives go in groups. One that fails does not stop the others; without the password there is no point in asking again. */
async function postGroups(data, ids) {
  let last = {}, missed = 0, why = '', lost = false;
  for (let i = 0; i < ids.length; i += GROUP) {
    const group = ids.slice(i, i + GROUP), a = last.locked ? last : await post({ ...data, id: group.join(' ') });
    if (!a.r?.ok) { missed += group.length; why = a.problem ?? translateServer(a.r.message); }
    lost ||= !a.r;
    last = a;
  }
  if (!missed) return last;
  const problem = T`${missed} of ${ids.length} archives were not changed: try again. ${why}`;
  return lost ? { problem } : { r: { ...last.r, ok: false, message: problem } };
}
function send(data, done) {
  inFlight++; frame++;
  queue = queue.then(async () => {
    const ids = data.id?.split(' ') ?? [], { r, problem } = await (ids.length > GROUP ? postGroups(data, ids) : post(data));
    inFlight--;
    if (/source|preferences|topics/.test(data.action)) loadSources();
    if (r) r.message = translateServer(r.message);
    if (!r) { say(problem); if (!inFlight) await refresh(); return; }
    if (!r.ok) say(r.message[0].toUpperCase() + r.message.slice(1));
    else done?.(r.message);
    if (!inFlight) { accept(r.state, r.ok && (data.action === 'save' || data.action === 'reset')); draw(); }
  });
}
/* Moves the rows at once, without waiting for the answer. */
function moveRows(ids, to) {
  const piles = ['suggested', 'waiting', 'rejected'], who = piles.flatMap(p => S[p]).filter(t => ids.includes(t.id));
  S = { ...S, ...Object.fromEntries(piles.map(p => [p, [...S[p].filter(t => !ids.includes(t.id)), ...(p === to ? who : [])]])) };
}
const PILE = { approve: 'waiting', reject: 'rejected', undo: 'suggested' };
function decide(action, ids) { moveRows(ids, PILE[action]); send({ action, id: ids.join(' ') }); }

/* ---------- hands ---------- */
const nameOf = id => entries().find(t => t.id === id)?.name ?? '';
D.addEventListener('click', e => {
  if (e.detail > 1 || !S) return;
  const b = e.target.closest('button'), r = e.target.closest('[data-r]');
  if (e.target.closest('a') || (!b && (!r || e.target.closest('.detail')))) return;
  const d = b ? b.dataset : { go: r.dataset.r };
  if (sourceClick(d)) return;
  if ('show' in d) { send({ action: 'login' }, () => loadMine()); return; }
  if (d.yes) { hush(); decide('approve', [d.yes]); }
  else if ('all' in d) {
    const ids = S.suggested.map(t => t.id);
    st.wave = true;
    say(T`${ids.length} archives approved`, () => decide('undo', ids));
    decide('approve', ids);
  } else if (d.no) {
    if (st.sel === d.no) st.sel = null;
    say(T`${nameOf(d.no)} rejected`, () => decide('undo', [d.no]));
    decide('reject', [d.no]);
  } else if (d.restore) { hush(); decide('undo', [d.restore]); if (!S.rejected.length) st.rejectedList = false; }
  else if (d.stop || d.start) { send({ action: d.stop ? 'stop' : 'start', id: d.stop || d.start }, say); return; }
  else if (d.take) {
    if (S.people.find(t => t.id === d.take)?.people.told) { send({ action: 'take', id: d.take }, say); return; }
    st.notice = d.take;
  } else if ('unread' in d) st.notice = null;
  else if (d.read) {
    const t = S.people.find(t => t.id === d.read);
    st.notice = null;
    if (t) { send({ action: 'told', id: t.people.id }); send({ action: 'take', id: t.id }, say); }
  } else if (d.reconsider) { send({ action: 'reconsider', id: d.reconsider }, say); return; }
  else if (d.conf) st.conf = d.conf;
  else if (d.noconf) st.conf = null;
  else if (d.gone) { st.conf = st.sel = null; send({ action: 'remove', id: d.gone }, say); }
  else if ('revert' in d) { const f = toast; hush(); f?.(); }
  else if ('next' in d) {
    if (S.engine?.kind === 'none') { openEngine(); return; }
    const m = nextMove();
    if (m?.open) { bring(m.open); st.sel = m.open; queueBox.open ||= entries().some(t => t.id === m.open && inQueue(t)); } else if (m?.tot) { st.tot = m.tot; st.max = m.max; }
    draw();
    if (m?.open) rowsById.get(m.open)?.scrollIntoView({ block: 'center', behavior: reducedMotion.matches ? 'auto' : 'smooth' });
    return;
  } else if ('more' in d) st.more = !st.more;
  else if (d.rows) extra[d.rows] = b.textContent === T`Show fewer` ? 0 : extra[d.rows] + rowsMax;
  else if ('rejected' in d) st.rejectedList = !st.rejectedList;
  else if ('pause' in d) { const action = S.paused ? 'resume' : 'pause'; S = { ...S, paused: !S.paused }; send({ action }); }
  else if ('save' in d) {
    const v = values(), same = defaults().every((x, i) => x === v[i]);
    send(same ? { action: 'reset' } : { action: 'save', ...Object.fromEntries(Object.values(FIELDS).map((n, i) => [n, v[i]])) }, say);
    return;
  } else if ('undo' in d) setFields(st.saved);
  else if ('defaults' in d) setFields(defaults());
  else if (d.go || d.s) {
    const id = d.go || d.s;
    if (inside.get(id) && !inside.get(id).files) inside.delete(id);  // opening it again asks again
    st.conf = null; st.sel = st.sel === id && !d.s ? null : id;
    if (d.s) bring(id);
    if (d.s && entries().some(t => t.id === id && inQueue(t))) queueBox.open = true;
    draw();
    if (d.s) rowsById.get(id)?.scrollIntoView({ block: 'nearest', behavior: reducedMotion.matches ? 'auto' : 'smooth' });
    return;
  } else return;
  draw();
});
D.addEventListener('keydown', e => {
  if (e.key === 'Escape' && st.conf !== null) { st.conf = null; draw(); }
  const i = e.target, k = i.dataset?.k;
  if (!k) return;
  if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
    e.preventDefault();
    adjust(k, (k === 'max' ? maximum() : st[k]) + (e.key === 'ArrowUp' ? 1 : -1) * (e.shiftKey ? 10 : 1));
    i._leave = true; draw();
  } else if (e.key === 'Enter') i.blur();
});
/* hovering a row lights up its piece of disk, and the other way round */
D.addEventListener('pointerover', e => {
  if (e.pointerType === 'touch' || !S) return;
  const s = e.target.closest?.('[data-s]'), r = e.target.closest?.('[data-r]'), id = s?.dataset.s ?? r?.dataset.r ?? null;
  if (id === st.hov && !!s === st.fromBar) return;
  st.hov = id; st.fromBar = !!s;
  for (const [k, x] of segments) x.classList.toggle('lit', k === id || k === st.sel);
  for (const [k, x] of rowsById) x.classList.toggle('lit', !!s && k === id);
  legend();
});
/* over a bar its number is shown; outside, the highest comes back */
D.addEventListener('pointerover', e => {
  const q = e.target.closest?.('[data-q]'), g = q?.closest('.gr');
  for (const p of D.querySelectorAll('[data-idle]')) p.textContent = g?.contains(p) ? q.dataset.q : p.dataset.idle;
});
const limits = k => {
  const total = diskSize() / GB;
  return { tot: [1, Math.floor(total - st.free)], free: [MIN_FREE, Math.floor(total - st.tot)], max: [1, st.tot] }[k];
};
function adjust(k, x) {
  const [a, b] = limits(k), y = Math.max(a, Math.min(b, Math.round(x) || 0));
  const suffix = { tot: T`, with ${st.free} always free`, free: T`, with ${st.tot} for Lastcopy`, max: T`, the same as the space for Lastcopy` }[k];
  st.hints[k] = y === Math.round(x) ? '' : x > b ? T`At most ${b} GB${suffix}` : T`At least ${a} GB`;
  st[k] = y;
}
D.addEventListener('input', e => {
  const h = e.target.id, k = e.target.dataset.k;
  if (k) {
    const x = e.target.value.trim(), [a, b] = limits(k);
    if (!/^\d+$/.test(x)) st.hints[k] = x ? T`Whole numbers only` : '';
    else if (+x >= a && +x <= b) adjust(k, +x);
  } else if (h === 'hTot') {
    adjust('tot', +e.target.value);
    st.hints = {}; dragging = true;
    if (choosing()) fitMax();
  } else return;
  draw();
});
D.addEventListener('change', e => {
  const k = e.target.dataset.k;
  if (k) {
    const x = e.target.value.trim();
    if (/^\d+$/.test(x)) adjust(k, +x); else st.hints[k] = '';
    e.target._leave = true;
  }
  dragging = false; draw();
});
const withoutMotion = f => { const x = live; live = false; f(); live = x; D.body.classList.toggle('live', x); };
new ResizeObserver(() => withoutMotion(draw)).observe(bar);
D.addEventListener('visibilitychange', () => { if (!D.hidden) refresh(); });
setInterval(() => { if (!D.hidden && !inFlight && !dragging && st.conf === null) refresh(); }, 60000);
setInterval(() => { if (!D.hidden && !inFlight && !dragging && S?.engine?.doing) refresh(); }, 5000);
/* During downloads it asks only for the numbers that change. */
setInterval(async () => {
  if (D.hidden || inFlight || dragging || !S?.kept.some(t => !t.completed)) return;
  const ticket = frame;
  try {
    const a = await (await fetch('/progress.json')).json();
    if (ticket !== frame || inFlight || dragging) return;
    S = { ...S, space: { ...S.space, free_on_disk: a.free }, kept: clampMissing(S.kept.map(t => ({ ...t, ...a.torrent[t.id] }))) };
    draw();
  } catch { /* refresh() reports it if Lastcopy is off */ }
}, 3000);
hush();
loadSources();
Promise.all([refresh(), D.fonts.ready]).then(() => { withoutMotion(draw); requestAnimationFrame(() => { live = true; D.body.classList.add('live'); }); if (location.hash === '#engine') openEngine(); });

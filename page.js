/* La pagina di Custode. Il server decide, qui si disegna e si prova l'effetto dei valori non salvati. */
const D = document, $ = q => D.querySelector(q), GB = 1e9, MOTO = 'cubic-bezier(.22,1,.36,1)';
const CAMPI = { tot: 'massimo_totale', lib: 'liberi_minimi', max: 'massimo_per_torrent' }, MINIMO_LIBERO = 10;
const calmo = matchMedia('(prefers-reduced-motion:reduce)');
// Tutto ciò che arriva da SciOp passa da qui prima di diventare HTML.
const esc = x => String(x).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const G = b => (b / GB).toLocaleString(LOCALE, { maximumFractionDigits: 1 }) + ' GB', tondo = b => Math.round(b / GB);
const somma = (v, f = t => t.byte) => v.reduce((s, t) => s + f(t), 0);

let S = null;                                   // l'ultimo stato mandato dal server
const st = { tot: 0, lib: 0, max: 0, sal: [0, 0, 0], sel: null, conf: null, hov: null, dallaBarra: false, rif: false, avviso: {}, onda: false };
let vivo = false, trascino = false, detto = null, timer;

/* ---------- conti ---------- */
const massimo = () => Math.min(st.max, st.tot);  // un torrent non può superare tutto lo spazio
const valori = () => [st.tot, st.lib, massimo()];
const cambiato = () => valori().some((x, i) => x !== st.sal[i]);
const attiva = () => S.acceso, fermo = () => S.pausa || !attiva();
const libero = () => S.spazio.libero_sul_disco;
const daScaricare = () => somma(S.in_attesa) + somma(S.custoditi, t => t.mancano);
/* il disco disegnato: quello libero adesso più quello che Custode ha già riempito */
const scala = () => (libero() === null ? (st.tot + st.lib) * GB : libero() + somma(S.custoditi, t => t.byte - t.mancano)) || GB;
const pieno = t => t.completo ? 100 : Math.min(99, Math.floor(100 * (1 - t.mancano / t.byte)));
const quota = t => t.completo ? 1 : 1 - t.mancano / t.byte;
const rapida = v => v < 1e6 ? `${Math.round(v / 1e3)} KB/s` : `${(v / 1e6).toLocaleString(LOCALE, { maximumFractionDigits: 1 })} MB/s`;

/* Anteprima: gli stessi conti di _riempi in cervello.py. Dopo Salva vale la risposta del server. */
function riempi() {
  if (libero() === null) return [];
  let occupato = somma(S.in_attesa) + somma(S.custoditi), manca = daScaricare();
  return S.candidati.filter(t => {
    const entra = t.byte <= massimo() * GB && occupato + t.byte <= st.tot * GB && libero() - manca - t.byte >= st.lib * GB;
    if (entra) { occupato += t.byte; manca += t.byte; }
    return entra;
  });
}
/* Anteprima: gli stessi conti di da_lasciare in cervello.py. */
function daLasciare() {
  let eccesso = somma(S.custoditi) - st.tot * GB;
  const altri = t => t.seeder - (t.completo ? 1 : 0), lista = [];
  for (const t of [...S.custoditi].sort((a, b) => b.detto_si - a.detto_si || altri(b) - altri(a))) {
    if (eccesso <= 0) break;
    lista.push(t); eccesso -= t.byte;
  }
  return lista.filter(t => t.detto_si || eccesso + t.byte > 0 || !(eccesso += t.byte, true)).map(t => t.id);
}
function voci() {
  const prova = cambiato(), via = new Set(prova ? daLasciare() : S.da_lasciare_per_spazio.map(t => t.id));
  const vere = new Set(S.prossimi.map(t => t.id));
  const nuova = t => S.provvisori ? 'forse' : vere.has(t.id) ? 'nuova' : 'poi';
  const mie = S.custoditi.map(t => ({ ...t, mia: true, pieno: pieno(t), quota: quota(t), copie: Math.max(0, t.seeder - (t.completo ? 1 : 0)),
    stato: t.detto_si ? 'esce' : via.has(t.id) ? 'ecc' : t.chiede_di_lasciare ? 'sicura' : t.completo ? 'mia' : 'arriva' }));
  const altre = [...S.in_attesa.map(t => ({ ...t, stato: 'detta' })),
    ...(prova || S.provvisori ? riempi() : S.prossimi).map(t => ({ ...t, stato: nuova(t) }))];
  return [...mie.sort((a, b) => b.byte - a.byte), ...altre.map(t => ({ ...t, mia: false, pieno: 0, quota: 0, copie: t.seeder }))];
}

/* ---------- parole ---------- */
const ora = iso => iso ? `${+iso.slice(11, 13)}:${iso.slice(14, 16)}` : '';
/* Quanti archivi completi sono stati riletti e trovati buoni: [valore, spiegazione]. */
function ricontrollati(completi) {
  const rotti = completi.filter(t => t.danni && t.mancano), ora = completi.find(t => t.in_controllo), ogni = S.preferenze.ricontrollo;
  return [T`${completi.filter(t => t.controllato && !t.mancano).length} su ${completi.length}`,
    rotti.length ? T`File rovinati in ${rotti.map(t => t.nome).join(', ')}: li riscarico da solo` : ora ? T`Adesso rileggo ${ora.nome}`
      : ogni ? T`Di notte: un giorno dopo il download, poi ogni ${pl(ogni, 'giorno', 'giorni')}` : T`Spento, si accende da Regole`];
}
/* Se da internet si riesce ad arrivare qui: [valore, spiegazione]. */
function daFuori(f) {
  if (!S.preferenze.controlla_porta) return [T`Non si sa`, T`Il controllo è spento`];
  if (!f || (f.ipv4 === null && f.ipv6 === null)) return [T`Non si sa`, T`Il controllo non ha risposto, riprovo da solo`];
  if (f.ipv4 && f.ipv6 !== false) return [T`Sì`, T`Gli altri possono collegarsi a te`];
  if (f.ipv4 || f.ipv6) return [f.ipv4 ? T`Solo IPv4` : T`Solo IPv6`, T`Chi usa ${f.ipv4 ? 'IPv6' : 'IPv4'} non può collegarsi a te per primo. La porta è la ${f.porta}`];
  return [T`No`, T`Condividi solo con chi contatti tu. Apri la porta ${f.porta} sul router e sul firewall`];
}
function primeScelte() {
  const quando = new Date(S.prime_scelte_dal), oggi = new Date(S.aggiornato);
  if (!S.prime_scelte_dal) return T`Aspetto la prima lettura`;
  if (quando <= oggi) return T`Prime scelte alla prossima lettura`;
  return T`Prime scelte ${quando.toDateString() === oggi.toDateString() ? T`oggi` : T`domani`} dopo le ${ora(S.prime_scelte_dal)}`;
}
const CASO = ' ' + T`Un po' a sorte, così ogni Custode ne salva di diverse.`;
const PRIMA = { rari: T`Prima quelle con una sola copia, poi le più cercate, finché ci stanno.`, richiesti: T`Prima quelle con più persone in attesa, finché ci stanno.`, numerosi: T`Prima le più piccole, così ce ne stanno di più.`, convenienti: T`Prima quelle che aiutano di più per ogni GB occupato.` };
const volte = () => S.preferenze.obiettivo.toLocaleString(LOCALE);
const finoA = t => ({ servono: T`Resta finché in rete non ci sono ${S.preferenze.altre_copie} altre copie complete per ${pl(S.preferenze.giorni_sicuro, 'giorno', 'giorni')} di fila, confermate dai tracker.` + ' ' + T`Poi aspetta ancora un po', per non uscire insieme agli altri Custode.`, sempre: T`Resta per sempre.`,
  obiettivo: `${T`Hai ridato ${G(t.caricati)} su ${G(t.byte * S.preferenze.obiettivo)}.`}${S.preferenze.tieni_rari ? ' ' + T`Se è ancora rara, resta comunque.` : ''}` })[S.preferenze.seed];
function titolo(v) {
  const di = s => v.filter(t => t.stato === s), nuove = di('nuova').length + di('poi').length, ecc = di('ecc').length;
  const sicura = di('sicura')[0], arrivano = di('arriva'), arriva = arrivano[0], coda = di('detta').length;
  if (S.pausa) return [T`In pausa`, T`Le letture continuano. Download e condivisione sono fermi.`];
  if (S.vpn === 'non attiva') return [T`Download spento`, T`Download e condivisione sono fermi. Ripartono da soli appena il servizio risponde.`];
  if (ecc && !cambiato()) return [pl(ecc, 'raccolta non ci sta', 'raccolte non ci stanno'), T`Scegli se lasciarle o ridare spazio a Custode. Intanto resta tutto sul disco.`];
  if (nuove) return [pl(nuove, 'raccolta da approvare', 'raccolte da approvare'), PRIMA[S.preferenze.scelta] + CASO];
  if (sicura) return [S.preferenze.seed === 'servono' ? T`${sicura.nome} ha abbastanza copie` : T`${sicura.nome} ha raggiunto l'obiettivo`, T`Puoi lasciarla e fare posto a una più rara.`];
  if (S.provvisori && !coda && !S.custoditi.length) return [primeScelte(), T`Queste raccolte sono provvisorie: servono cinque letture in 24 ore.`];
  if (arriva) {
    const fatti = somma(arrivano, t => t.byte - t.mancano), v = somma(arrivano, t => t.velocita);
    return [arrivano.length === 1 ? T`${arriva.nome} al ${arriva.pieno}%` : T`Scarico ${arrivano.length} raccolte`,
      T`${G(fatti)} su ${G(somma(arrivano))}, ${v ? rapida(v) : T`cerco chi ha i file`}.`];
  }
  if (coda) return [T`Tutto approvato`, attiva() ? T`I download partono entro 5 minuti, se c'è posto.` : T`I download partono appena il servizio è acceso.`];
  if (S.custoditi.length) return [T`${pl(S.custoditi.length, 'raccolta', 'raccolte')} in custodia`, T`Tutte complete e condivise.`];
  return [T`Nessuna raccolta da approvare`, T`Con questo spazio e i numeri di adesso non ce n'è nessuna adatta.`];
}
const daGiorni = t => t.giorni ? T`Sul disco da ${pl(t.giorni, 'giorno', 'giorni')}.` : T`Sul disco da oggi.`;
const motivo = t => st.conf === t.id
  ? [T`I file di ${esc(t.nome)} vengono cancellati subito dal disco.`, t.copie === 1 ? T`In rete resta 1 copia completa.` : T`In rete restano ${t.copie} copie complete.`, t.copie < 3 ? T`È tra le ultime copie rimaste.` : ''].join(' ')
  : ({
    nuova: () => t.copie > 1 ? T`Ha solo ${t.copie} copie complete e sta nello spazio che avanza dopo le più rare.`
      : t.in_attesa ? T`Ne resta una sola copia completa, e ${pl(t.in_attesa, 'persona sta', 'persone stanno')} provando a scaricarla.` : T`Ne resta una sola copia completa.`,
    poi: () => T`Entra nelle scelte se salvi questi valori.`,
    forse: () => T`Scelta provvisoria, dai numeri di adesso. Letture fatte: ${S.letture} su 5.`,
    detta: () => attiva() ? T`Approvata. Il download parte entro 5 minuti, se c'è posto.` : T`Approvata. Il download parte appena il servizio è acceso.`,
    mia: () => `${daGiorni(t)} ${finoA(t)}`,
    arriva: () => `${T`Scaricati ${G(t.byte - t.mancano)} su ${G(t.byte)}.`}${ferma(t) ? ' ' + T`Riprende da qui.` : ''}`,
    sicura: () => S.preferenze.seed === 'obiettivo' ? `${daGiorni(t)} ${T`Hai ridato ${G(t.caricati)}: obiettivo raggiunto. Se non fai niente, resta.`}` : `${daGiorni(t)} ${T`Ha ${t.copie} altre copie complete, quindi puoi fare posto a una più rara. Se non fai niente, resta.`}`,
    ecc: () => [T`Con lo spazio scelto non ci stanno tutte, e questa è tra le più al sicuro.`, t.copie < 3 ? T`Attenzione: è comunque tra le ultime copie rimaste.` : '', T`Niente si cancella senza il tuo sì.`].filter(Boolean).join(' '),
    esce: () => T`Hai detto sì. La lascio appena posso, al massimo una al giorno.`,
  })[t.stato]();

/* ---------- storico ---------- */
const PASSI = [1, 3, 6, 12, 24].map(o => o * 3600), BARRE = 48;
const quandoE = (ts, passo) => new Date(ts * 1000).toLocaleString(LOCALE, { weekday: 'short', day: 'numeric', month: 'short', ...(passo < 86400 ? { hour: 'numeric', minute: '2-digit' } : {}) });
/* Raggruppa i punti [ts, n] tenendo il massimo. null = in quel momento non ho misurato, che è diverso da zero. */
function gruppi(punti, minimo, adesso) {
  const buoni = punti.filter(p => p[1] !== null);
  if (!buoni.length) return { passo: minimo, barre: [] };
  const da = buoni[0][0], passo = PASSI.find(p => p >= minimo && (adesso - da) / p < BARRE - 1) ?? 86400;
  const primo = Math.floor(da / passo), quante = Math.max(12, Math.floor(adesso / passo) - primo + 1), inizio = Math.floor(adesso / passo) - quante + 1;
  const max = new Map;
  for (const [ts, n] of buoni) { const k = Math.floor(ts / passo); max.set(k, Math.max(n, max.get(k) ?? 0)); }
  return { passo, barre: Array.from({ length: quante }, (_, i) => [(inizio + i) * passo, max.get(inizio + i) ?? null]) };
}
function grafico(nome, adesso, punti, minimo, classe, vuoto) {
  const { passo, barre } = gruppi(punti, minimo, Date.parse(S.aggiornato) / 1000), top = Math.max(0, ...barre.map(b => b[1] ?? 0));
  const riposo = barre.length ? T`Massimo ${top}, da ${quandoE(barre.find(b => b[1] !== null)[0], 86400)}` : vuoto;
  return `<div class="gr ${classe}"><p>${nome}</p><p class="ora">${adesso ?? '?'}</p><div class="barre" role="img" aria-label="${T`${nome}: adesso ${adesso ?? T`non si sa`}. ${riposo}`}">${barre.map(([ts, n]) => `<i data-q="${n === null ? T`Nessuna misura` : n}, ${quandoE(ts, passo)}"><b class="${n === null ? 'manca' : n ? '' : 'zero'}" style="height:${n ? Math.max(8, n / top * 100) : 0}%"></b></i>`).join('')}</div><p class="m" data-riposo="${riposo}">${riposo}</p></div>`;
}
const storico = t => grafico(T`Collegati a te adesso`, t.peer, t.storia_collegati, 3600, 'tua', T`Comincio a contare adesso`)
  + grafico(T`Copie complete in rete`, t.seeder, t.storia_rete.map(r => [r[0], r[1]]), 21600, '', T`Nessuna lettura`)
  + grafico(T`Persone in attesa in rete`, t.in_attesa, t.storia_rete.map(r => [r[0], r[2]]), 21600, '', T`Nessuna lettura`);
const conChi = n => n ? pl(n, 'collegato', 'collegati') : T`nessuno collegato`;

const SPUNTA = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5 6.5 11.5 12.5 5"/></svg>';
const FRECCIA = '<svg class="fr" viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4"/></svg>';
const bottone = (cosa, t, testo, classe = 'b') => `<button class="${classe}" data-${cosa}="${esc(t.id)}" aria-label="${testo}, ${esc(t.nome)}">${testo}</button>`;
const ferma = t => fermo() || t.fermato;
const lascia = (t, perche) => `<span style="margin-right:12px">${perche}</span>` + bottone('conf', t, T`Lascia`);
const azioni = t => t.mia && st.conf === t.id ? bottone('noconf', t, T`Annulla`, 'bq') + bottone('via', t, T`Cancella ${G(t.byte - t.mancano)}`, 'b d') : ({
  nuova: () => bottone('no', t, T`Rifiuta`, 'bq') + bottone('si', t, T`Approva`),
  poi: () => `<span>${T`Dopo Salva`}</span>`,
  forse: () => `<span>${T`Provvisoria`}</span>`,
  detta: () => `<span class="fatto">${SPUNTA}${attiva() ? T`In coda` : T`In attesa`}</span>` + bottone('rip', t, T`Annulla`, 'bq'),
  mia: () => `<span>${ferma(t) ? T`È ferma` : T`Condivisa, ${conChi(t.peer)}`}</span>`,
  arriva: () => '<span class="scar"><span></span><i><i></i></i></span>',  // numeri e barra li mette vesti()
  sicura: () => lascia(t, T`Al sicuro`),
  ecc: () => cambiato() ? `<span>${T`Non ci sta`}</span>` : lascia(t, T`Non ci sta`),
  esce: () => `<span>${T`La lascio appena posso`}</span>`,
})[t.stato]();

/* ---------- pezzi che restano gli stessi, così si muovono invece di essere ridisegnati ---------- */
const muovi = () => vivo && !trascino && !calmo.matches;  // mentre trascini risponde subito, niente dissolvenze
function testo(e, x, anima) {
  if (e._t === x) return;
  e._t = x; e.innerHTML = x;
  if (anima && muovi()) e.animate([{ opacity: 0, transform: 'translateY(4px)' }, { opacity: 1, transform: 'none' }], { duration: 200, easing: MOTO });
}
function conta(e, x, f) {
  const da = e._v ?? x;
  e._v = x; cancelAnimationFrame(e._r);
  if (!muovi() || da === x) { e.innerHTML = f(x); return; }
  const t0 = performance.now();
  (function giro() {
    const p = Math.min(1, (performance.now() - t0) / 260), q = 1 - (1 - p) ** 3;
    e.innerHTML = f(da + (x - da) * q);
    if (p < 1) e._r = requestAnimationFrame(giro);
  })();
}
const righe = new Map, segm = new Map, lista = $('#lista'), segs = $('.segs'), bar = $('.bar');
function riga(t) {
  const e = D.createElement('div');
  e.dataset.r = t.id;
  e.innerHTML = `${FRECCIA}<button class="nome" data-va="${esc(t.id)}"><span></span><small></small></button><span class="cop"><span class="tac" aria-hidden="true">${'<i></i>'.repeat(5)}<i class="tu"></i></span><span></span></span><span class="att"></span><span class="gb"></span><span class="az"></span><div class="det" hidden><div></div><div class="storia"></div><div class="cmd"></div></div>`;
  return e;
}
function vesti(e, t, i) {
  const q = x => e.querySelector(x), aperta = st.sel === t.id || st.conf === t.id;
  e.className = `riga corpo ${t.stato} ${aperta ? 'apre' : ''} ${st.conf === t.id ? 'conf' : ''} ${st.dallaBarra && st.hov === t.id ? 'vi' : ''}`;
  e.style.setProperty('--i', st.onda ? Math.min(i, 8) : 0);
  q('.nome span').textContent = t.nome;
  testo(q('.nome small'), `${esc(parola(t.raccolta))}<em>, ${pl(t.in_attesa, 'persona in attesa', 'persone in attesa')}</em>`);
  q('.nome').setAttribute('aria-expanded', aperta);
  e.querySelectorAll('.tac i:not(.tu)').forEach((x, n) => { x.className = n < t.copie ? 'si' : ''; });
  const tu = q('.tu');
  tu.className = 'tu' + (t.mia || t.stato === 'detta' ? ' c' : '');
  tu.style.setProperty('--p', t.quota);
  q('.cop>span:last-child').textContent = pl(t.copie, 'copia', 'copie') + (t.pieno === 100 ? ' ' + T`+ la tua` : '');
  q('.att').textContent = t.in_attesa;
  q('.gb').textContent = G(t.byte);
  const az = q('.az'), h = azioni(t);
  if (az._t !== h) {
    const fuoco = az.contains(D.activeElement);
    az._t = h; az.innerHTML = h;
    if (fuoco) az.querySelector('button')?.focus();
  }
  const scar = q('.scar');
  if (scar) {
    scar.firstChild.textContent = ferma(t) ? T`Ferma al ${t.pieno}%` : t.velocita ? `${t.pieno}%, ${rapida(t.velocita)}` : T`${t.pieno}%, in attesa`;
    scar.style.setProperty('--p', t.quota);
  }
  const d = q('.det');
  d.hidden = !aperta;
  if (aperta && t.mia) {
    testo(d.querySelector('.storia'), storico(t));
    testo(d.querySelector('.cmd'), bottone(t.fermato ? 'riparti' : 'ferma', t, t.fermato ? T`Riprendi` : T`Ferma`) + bottone('conf', t, T`Togli dal disco`, 'bq'));
  }
  if (aperta) testo(d.firstChild, `<p>${motivo(t)}</p><p class="m">${t.file === t.nome ? '' : esc(t.file) + ', '}<a href="${esc(t.link)}" target="_blank" rel="noreferrer">${T`apri su ${esc(t.fonte)}`}</a></p>`);
}
function scorri(cambia) {
  const chi = [...lista.children, ...D.querySelectorAll('.sotto')].filter(e => !e._via);
  const prima = new Map(chi.map(e => [e, e.getBoundingClientRect().top]));
  chi.forEach(e => e._a?.cancel());
  cambia();
  if (!muovi()) return;
  for (const [e, y] of prima) {
    if (!e.isConnected || e._via) continue;
    const dy = y - e.getBoundingClientRect().top;
    if (Math.abs(dy) > .5) e._a = e.animate([{ transform: `translateY(${dy}px)` }, { transform: 'none' }], { duration: 260, easing: MOTO });
  }
}
function togli(e) {
  if (!muovi()) return e.remove();
  const y = e.offsetTop, w = e.offsetWidth;
  e._via = true; e.inert = true;
  Object.assign(e.style, { position: 'absolute', top: y + 'px', left: 0, width: w + 'px', zIndex: -1 });
  e.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 140, easing: MOTO, fill: 'forwards' }).onfinish = () => e.remove();
}

/* ---------- disegno ---------- */
function disegnaDisco(v, vivi) {
  const tutto = scala(), L = bar.clientWidth, max = Math.floor(tutto / GB);
  let x = 0;
  for (const t of v) {
    let e = segm.get(t.id);
    const nuovo = !e;
    if (nuovo) {
      e = D.createElement('button');
      e.dataset.s = t.id; e.tabIndex = -1;
      e.innerHTML = '<i class="tr"></i><i class="ti"></i><i class="pi"></i><span></span>';
      segs.append(e); segm.set(t.id, e);
    }
    e.className = `seg ${t.mia || t.stato === 'detta' ? 'preso' : ''} ${t.stato === 'ecc' || t.stato === 'esce' ? 'ecc' : ''} ${t.stato === 'arriva' ? 'arriva' : ''} ${st.hov === t.id || st.sel === t.id ? 'vi' : ''}`;
    e.style.cssText = `left:${x / tutto * 100}%;width:${t.byte / tutto * 100}%;--p:${t.quota}`;
    e.setAttribute('aria-label', `${t.nome}, ${G(t.byte)}`);
    const nome = t.stato === 'arriva' ? `${t.nome} ${t.pieno}%` : t.nome;
    e.lastChild.textContent = nome;
    e.lastChild.className = t.byte / tutto * L < nome.length * 7.4 + 32 ? 'no' : '';
    x += t.byte;
    if (nuovo && muovi()) e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, easing: MOTO });
  }
  for (const [id, e] of segm) {
    if (vivi.has(id)) continue;
    segm.delete(id); e.lastChild.className = 'no'; e.disabled = true;
    if (muovi()) e.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 120, fill: 'forwards' }).onfinish = () => e.remove();
    else e.remove();
  }
  const dove = f => Math.max(0, Math.min(1, f)), xt = dove(st.tot * GB / tutto), xl = dove(1 - st.lib * GB / tutto);
  $('#mTot').style.left = xt * 100 + '%'; $('#mLib').style.left = xl * 100 + '%';
  $('.riserva').style.width = (1 - xl) * 100 + '%';
  const hT = $('#hTot'), hL = $('#hLib');
  hT.max = hL.max = max;
  if (!trascino) { hT.value = st.tot; hL.value = max - st.lib; }
  hT.setAttribute('aria-valuetext', st.tot + ' GB'); hL.setAttribute('aria-valuetext', st.lib + ' GB');
  const et = $('#eTot'), el = $('#eLib');
  et.innerHTML = T`<span class="lu">Custode fino a </span><b>${st.tot} GB</b>`;
  el.innerHTML = T`<b>${st.lib} GB</b> <span class="lu">sempre </span>liberi`;
  const inizio = Math.min(L - el.offsetWidth, xl * L);
  el.style.left = inizio + 'px';
  et.style.left = Math.max(0, Math.min(xt * L, inizio - 12) - et.offsetWidth) + 'px';
}
function disegnaElenco(v, vivi) {
  scorri(() => {
    for (const [id, e] of righe) if (!vivi.has(id)) { righe.delete(id); togli(e); }
    let prima = null;
    v.forEach((t, i) => {
      let e = righe.get(t.id);
      const nuovo = !e;
      if (nuovo) righe.set(t.id, e = riga(t));
      const posto = prima ? prima.nextElementSibling : lista.firstElementChild;
      if (posto !== e) lista.insertBefore(e, posto);
      vesti(e, t, i);
      prima = e;
      if (nuovo && muovi()) e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 220, delay: 60, easing: MOTO, fill: 'backwards' });
    });
    const vuota = lista.querySelector('.vuota');
    if (!v.length && !vuota) lista.insertAdjacentHTML('beforeend', '<p class="vuota">' + T`Nessuna raccolta sta in questo spazio` + '</p>');
    else if (v.length) vuota?.remove();
    const rf = S.rifiutati;
    testo($('#rif'), rf.length ? `<button class="bq" data-rif aria-expanded="${st.rif}">${pl(rf.length, 'rifiutata', 'rifiutate')}</button>${st.rif ? `<ul>${rf.map(t => `<li>${esc(t.nome)}${bottone('rip', t, T`Rimetti tra le scelte`, 'bq')}</li>`).join('')}</ul>` : ''}` : '');
  });
}
function disegnaSotto() {
  const escluse = S.candidati.filter(t => t.seeder === 1 && t.byte > massimo() * GB).length;
  const spiega = { tot: T`Il massimo che può occupare`, lib: T`Sotto questa soglia i download si fermano`,
    max: escluse ? pl(escluse, 'raccolta con una sola copia resta esclusa', 'raccolte con una sola copia restano escluse') : T`Nessuna con una sola copia resta esclusa` };
  Object.keys(CAMPI).forEach((k, n) => {
    const i = $(`[data-k=${k}]`), p = $('#p' + k);
    i.disabled = libero() === null;
    if (i !== D.activeElement || i._lascia) i.value = valori()[n];
    i._lascia = false;
    p.textContent = st.avviso[k] || spiega[k];
    p.classList.toggle('av', !!st.avviso[k]);
  });
  $('#part').hidden = libero() === null || partenza().every((x, i) => x === valori()[i]);
  $('#oss').textContent = S.osservate;
  $('#cop').textContent = S.ultima_copia ? new Date(S.ultima_copia).toLocaleDateString(LOCALE, { day: 'numeric', month: 'long' }) : T`Nessuna`;
  [$('#riv').textContent, $('#ris').textContent] = ricontrollati(S.custoditi.filter(t => t.completo));
  [$('#fuv').textContent, $('#fus').textContent] = daFuori(S.da_fuori);
  $('#let').textContent = S.prossima_lettura ? T`Una ogni ${S.preferenze.ore_lettura} ore, la prossima dopo le ${ora(S.prossima_lettura)}` : T`Una ogni ${S.preferenze.ore_lettura} ore`;
  $('#letn').textContent = S.provvisori ? T`${S.letture} su ${5}` : S.letture;
  const gruppi = [[T`Senza copie complete`, T`Non si possono scaricare`, S.senza_seeder], [T`Troppo grandi`, T`Una sola copia, ma oltre il limite che hai scelto`, S.troppo_grandi],
    [T`Lasciate`, T`Ormai al sicuro`, S.lasciati], [T`Rinunciate`, T`Download fermo da ${pl(S.preferenze.fermo_massimo, 'giorno', 'giorni')} o più pesante del previsto`, S.rinunciati]];
  testo($('#elenchi'), gruppi.filter(g => g[2].length).map(([nome, sotto, l]) => `<details class="gruppo"><summary class="voce4"><div><h2>${nome}</h2><p class="m">${sotto}</p></div><span class="val">${l.length}</span>${FRECCIA}</summary><ul>${l.map(t => `<li><a href="${esc(t.link)}" target="_blank" rel="noreferrer">${esc(t.nome)}</a><span>${G(t.byte)}${l === S.lasciati || l === S.rinunciati ? bottone('ripensa', t, T`Rimetti`, 'bq') : ''}</span></li>`).join('')}</ul></details>`).join('')
    + (S.caricati_in_tutto ? `<div class="voce4"><div><h2>${T`Caricati`}</h2><p class="m">${T`Dati dati agli altri finora`}</p></div><span class="val">${G(S.caricati_in_tutto)}</span></div>` : ''));
}
/* ---------- fonti e modalità ---------- */
let F = null, A = [];                            // il catalogo e gli argomenti mandati dal server
const ALTRO = 'altro';
const fo = { cerca: '', tutte: false, quante: 12, argomento: '', sito: '', rari: false };
const MODI = { '': T`Come le altre`, rari: T`Più rari`, richiesti: T`Più richiesti`, numerosi: T`Più numerosi`, convenienti: T`Più utili per GB` };
const LINK = /(academictorrents\.com\/collection|sciop\.net\/datasets)\/./i;
const semplice = x => x.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
const rarita = f => f.rari === null ? T`Non ancora contati` : f.rari ? (f.rari_gb ? `${pl(f.rari, 'raro', 'rari')}, ${f.rari_gb.toLocaleString(LOCALE)} GB` : T`${pl(f.rari, 'raro', 'rari')}, meno di 0,1 GB`) : T`Nessuno raro`;
const nomeArgomento = id => parola(A.find(a => a.id === id)?.nome ?? 'Altro') ?? T`Altro`;
const suoi = f => f.argomenti.length ? f.argomenti : [ALTRO];
/* Una volta sola per catalogo: il testo in cui si cerca, senza accenti e con i nomi degli argomenti. */
const preparate = l => l.map(f => ({ ...f, _n: semplice(`${f.nome} ${f.titolo}`), _t: semplice([f.nome, f.titolo, f.descrizione, f.da, ...suoi(f).map(nomeArgomento)].join(' ')) }));
function fonte(f) {
  const id = esc(f.id), nome = esc(f.nome);
  return `<div class="fonte"><div>${f.accesa ? `<input class="nomef" data-fnome="${id}" value="${nome}" maxlength="80" aria-label="${T`Nome di ${nome}`}">` : `<p><b style="font-weight:500">${nome}</b></p>`}<p class="m"><a href="${esc(f.link)}" target="_blank" rel="noreferrer">${esc(f.da)}</a>, ${suoi(f).map(a => esc(nomeArgomento(a))).join(', ')}</p>${f.descrizione || f.titolo !== f.nome ? `<p class="m" title="${esc(f.descrizione || f.titolo)}">${esc(f.descrizione || f.titolo)}</p>` : ''}</div><span class="r">${rarita(f)}</span>`
    + (f.accesa ? `<select data-fscelta="${id}" aria-label="${T`Cosa prende prima da ${nome}`}">${Object.entries(MODI).map(([k, v]) => `<option value="${k}"${k === f.scelta ? ' selected' : ''}>${v}</option>`).join('')}</select>` : '<span></span>')
    + `<button class="sw" role="switch" data-fonte="${id}" aria-checked="${f.accesa}" aria-label="${nome}"${f.vietata ? ' disabled' : ''}></button></div>`;
}
/* Tutti i filtri tranne l'argomento: così accanto a ogni argomento c'è quante ne troveresti. */
function filtrate(parole) {
  return F.filter(f => (fo.tutte || f.accesa) && (!fo.sito || f.da === fo.sito) && (!fo.rari || f.rari > 0) && parole.every(p => f._t.includes(p)));
}
function disegnaArgomenti(base) {
  const quante = new Map;
  for (const f of base) for (const a of suoi(f)) quante.set(a, (quante.get(a) ?? 0) + 1);
  const chip = (id, nome, n) => `<button data-argo="${id}" aria-pressed="${fo.argomento === id}"${n || fo.argomento === id ? '' : ' disabled'}>${esc(nome)}<span>${n}</span></button>`;
  const e = $('#argo'), fuoco = e.contains(D.activeElement) ? D.activeElement.dataset.argo : null;
  testo(e, chip('', T`Tutti`, base.length) + [...A, { id: ALTRO, nome: T`Altro` }].map(a => chip(a.id, parola(a.nome), quante.get(a.id) ?? 0)).join(''));
  if (fuoco !== null) e.querySelector(`[data-argo="${fuoco}"]`)?.focus();
}
function disegnaFonti() {
  if (!F) return;
  const link = LINK.test(fo.cerca), parole = link ? [] : semplice(fo.cerca).split(/\s+/).filter(Boolean);
  const base = filtrate(parole), nelNome = f => parole.length && parole.every(p => f._n.includes(p));
  const trovate = base.filter(f => !fo.argomento || suoi(f).includes(fo.argomento))
    .sort((a, b) => nelNome(b) - nelNome(a) || (b.rari ?? -1) - (a.rari ?? -1) || a.nome.localeCompare(b.nome));
  const filtri = parole.length || fo.argomento || fo.sito || fo.rari;
  $('#fn').textContent = T`${F.filter(f => f.accesa).length} accese su ${F.length}`;
  $('[data-aggiungi]').hidden = $('#diritti').hidden = !link;
  $('#argo').hidden = $('.filtri').hidden = link;
  disegnaArgomenti(base);
  D.querySelectorAll('[data-ftutte]').forEach(b => b.setAttribute('aria-pressed', !!b.dataset.ftutte === fo.tutte));
  $('#fsito').value = fo.sito; $('#frari').checked = fo.rari;
  testo($('#trovate'), link || !filtri ? '' : `${pl(trovate.length, 'fonte trovata', 'fonti trovate')}<button class="bq" data-fpulisci>${T`Togli i filtri`}</button>`);
  $('#trovate').hidden = link || !filtri;
  const fuoco = D.activeElement?.closest?.('#flista') && D.activeElement.dataset;
  testo($('#flista'), link ? `<p class="vuota">${T`Premi Aggiungi per accendere questa fonte`}</p>` : trovate.length ? trovate.slice(0, fo.quante).map(fonte).join('')
    : `<p class="vuota">${fo.tutte ? T`Nessuna fonte con questi filtri` : T`Nessuna fonte accesa con questi filtri. Premi Tutte per cercare anche tra le altre`}</p>`);
  if (fuoco) [...D.querySelectorAll('#flista [data-fonte],#flista [data-fscelta]')].find(e => (fuoco.fonte && e.dataset.fonte === fuoco.fonte) || (fuoco.fscelta && e.dataset.fscelta === fuoco.fscelta))?.focus();
  const altre = $('[data-faltre]');
  altre.hidden = link || trovate.length <= fo.quante;
  altre.textContent = T`Mostra altre ${Math.min(24, trovate.length - fo.quante)}`;
}
/* Chi cerca o sceglie un filtro vuole vedere tutto il catalogo. Accese resta una scelta fatta apposta. */
function filtra(cambi) {
  const pulito = !fo.cerca && !fo.argomento && !fo.sito && !fo.rari;
  Object.assign(fo, { quante: 12 }, pulito ? { tutte: true } : {}, cambi);
  disegnaFonti();
}
async function leggiFonti() {
  try {
    const [f, a] = await Promise.all(['/fonti.json', '/argomenti.json'].map(x => fetch(x)));
    if (!f.ok || !a.ok) return;
    A = await a.json(); F = preparate((await f.json()).map(nomeTradotto));
    testo($('#fsito'), `<option value="">${T`Tutti i siti`}</option>` + [...new Set(F.map(x => x.da))].sort().map(x => `<option>${esc(x)}</option>`).join(''));
    disegnaFonti();
  } catch { /* se Custode è spento lo dice rileggi() */ }
}
const REGOLE = [
  [T`Velocità e orari`, T`Quanta connessione può usare`, [['upload_giorno', T`Upload di giorno`, T`Quanto può inviare`, 'KB/s'], ['upload_notte', T`Upload di notte`, T`Quanto può inviare`, 'KB/s'],
    ['notte_da', T`La notte comincia alle`, T`Da 0 a 23`, T`ore`], ['notte_a', T`La notte finisce alle`, T`Da 0 a 24`, T`ore`],
    ['download', T`Download`, T`0 vuol dire senza limite`, 'KB/s'], ['peer_massimi', T`Persone collegate`, T`Al massimo, in tutto`, '']]],
  [T`Regole`, T`Cosa è raro e quando è al sicuro`, [['raro_fino_a', T`È raro fino a`, T`Copie complete in rete`, T`copie`], ['altre_copie', T`È al sicuro con`, T`Altre copie complete, oltre alla tua`, T`copie`],
    ['giorni_sicuro', T`Per quanto tempo`, T`Giorni di fila con quelle copie`, T`giorni`], ['custodia_minima', T`Tienilo almeno`, T`Prima di proporre di lasciarlo`, T`giorni`],
    ['fermo_massimo', T`Rinuncia dopo`, T`Se un download non avanza`, T`giorni`], ['ore_lettura', T`Legge le fonti ogni`, T`Più spesso, dati più freschi`, T`ore`, [3, 6, 12]],
    ['ricontrollo', T`Ricontrolla i file ogni`, T`0 vuol dire mai`, T`giorni`]]]];
$('#regole').innerHTML = REGOLE.map(([nome, sotto, voci]) => `<details class="gruppo"><summary class="voce4"><div><h2>${nome}</h2><p class="m">${sotto}</p></div>${FRECCIA}</summary>${voci.map(([k, n, s, u, scelte]) =>
  `<div class="voce4"><div><h2 id="r-${k}">${n}</h2><p class="m">${s}</p></div><label>${scelte ? `<select data-p="${k}" aria-labelledby="r-${k}">${scelte.map(x => `<option>${x}</option>`).join('')}</select>` : `<input inputmode="numeric" data-p="${k}" aria-labelledby="r-${k}">`}${u}</label></div>`).join('')}</details>`).join('');
function disegnaPreferenze() {
  const p = S.preferenze;
  $('#psc').textContent = { rari: T`Chi ha una sola copia`, richiesti: T`Chi ha più persone in attesa`, numerosi: T`I più piccoli, per averne tanti`, convenienti: T`Poche copie, tanta attesa e poco peso` }[p.scelta];
  $('#pse').textContent = { servono: T`Fino a ${p.altre_copie} altre copie per ${pl(p.giorni_sicuro, 'giorno', 'giorni')}`, sempre: T`Non propone mai di lasciarli`, obiettivo: T`Fino a ${volte()} volte il suo peso` }[p.seed];
  for (const e of D.querySelectorAll('[data-p]')) if (e !== D.activeElement || e.tagName === 'SELECT') e.value = e.dataset.p === 'obiettivo' ? volte() : p[e.dataset.p];
  for (const e of D.querySelectorAll('[data-psw]')) e.setAttribute('aria-checked', p[e.dataset.psw]);
  for (const e of D.querySelectorAll('[data-ob]')) e.hidden = p.seed !== 'obiettivo';
}
function preferisci(cambi, disfa) {
  const prima = S.preferenze;
  S = { ...S, preferenze: { ...prima, ...cambi } };
  const testi = c => Object.fromEntries(Object.entries(c).map(([k, v]) => [k, v === true ? 'si' : v === false ? 'no' : v]));
  manda({ azione: 'preferenze', ...testi(cambi) }, x => di(disfa ?? x, disfa ? () => preferisci(Object.fromEntries(Object.keys(cambi).map(k => [k, prima[k]]))) : null));
  disegna();
}
function cambiaFonte(id, cambi, dati) {
  F = preparate(F.map(f => f.id === id ? { ...f, ...cambi } : f));
  manda({ id, ...dati }, di);
  disegnaFonti();
}
D.addEventListener('input', e => {
  if (e.target.id === 'fq') filtra({ cerca: e.target.value });
});
D.addEventListener('change', e => {
  const { p, fscelta, fnome } = e.target.dataset, v = e.target.value;
  if (e.target.id === 'fsito') { filtra({ sito: v }); return; }
  if (e.target.id === 'frari') { filtra({ rari: e.target.checked }); return; }
  if (fnome) { cambiaFonte(fnome, { nome: v.trim() || F.find(f => f.id === fnome).titolo }, { azione: 'nome_fonte', nome: v }); return; }
  if (fscelta) cambiaFonte(fscelta, { scelta: v }, { azione: 'scelta_fonte', scelta: v });
  else if (p === 'obiettivo') {
    const n = +v.trim().replace(',', '.');
    if (n > 0 && n <= 100) preferisci({ obiettivo: Math.round(n * 100) / 100 }); else { di(T`Scrivi un numero tra 0,1 e 100`); e.target.value = volte(); }
  } else if (p === 'scelta' || p === 'seed' || p === 'lingua') preferisci({ [p]: v });
  else if (p) {  // tutti gli altri sono numeri interi: i limiti li controlla il server
    if (/^\d{1,6}$/.test(v.trim())) preferisci({ [p]: +v }); else { di(T`Scrivi un numero intero`); e.target.value = S.preferenze[p]; }
  }
});
D.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.id === 'fq' && LINK.test(fo.cerca)) aggiungiFonte(); });
function aggiungiFonte() {
  di(T`Controllo la fonte`);
  manda({ azione: 'aggiungi_fonte', link: fo.cerca }, x => { $('#fq').value = ''; Object.assign(fo, { cerca: '', argomento: '', sito: '', rari: false, tutte: false }); disegnaFonti(); di(x); });
}
function clicFonti(d) {
  if ('aggiungi' in d) aggiungiFonte();
  else if ('ftutte' in d) Object.assign(fo, { tutte: !!d.ftutte, quante: 12 });
  else if ('argo' in d) filtra({ argomento: fo.argomento === d.argo ? '' : d.argo });
  else if ('fpulisci' in d) { $('#fq').value = ''; Object.assign(fo, { cerca: '', argomento: '', sito: '', rari: false, quante: 12 }); $('#fq').focus(); }
  else if ('faltre' in d) fo.quante += 24;
  else if ('prefpart' in d) manda({ azione: 'preferenze_partenza' }, di);
  else if (d.fonte) { const accesa = !F.find(f => f.id === d.fonte).accesa; cambiaFonte(d.fonte, { accesa }, { azione: 'fonte', accesa: accesa ? 'si' : 'no' }); }
  else if (d.psw) preferisci({ [d.psw]: !S.preferenze[d.psw] }, d.psw === 'automatico' && !S.preferenze.automatico ? T`Ora scarica e lascia da solo` : undefined);
  else return false;
  disegnaFonti();
  return true;
}
function disegnaSalva(v) {
  const e = $('#salva'), c = cambiato();
  if (c) {
    const via = v.filter(t => t.stato === 'ecc').map(t => t.nome), nuove = v.filter(t => !t.mia);
    e.querySelector('p').textContent = via.length
      ? T`Non ci stanno: ${via.join(', ')}. Niente si cancella senza il tuo sì`
      : nuove.length ? T`Con questi valori: ${pl(nuove.length, 'raccolta', 'raccolte')}, ${tondo(somma(nuove))} GB`
        : S.custoditi.length ? T`Le raccolte restano al loro posto` : T`Non ci sta nessuna raccolta`;
  }
  e.classList.toggle('su', c); e.inert = !c;
}
function disegna() {
  if (!S) return;
  const v = voci(), vivi = new Set(v.map(t => t.id)), [h, hs] = titolo(v), morto = libero() === null;
  $('#P').hidden = false;
  D.body.classList.toggle('vivo', vivo && !trascino);
  bar.parentElement.classList.toggle('mosso', vivo && !trascino);
  const [sx, sc] = S.pausa ? [T`In pausa`, ''] : { attiva: [T`VPN attiva`, 'ok'], 'senza VPN': [T`Attivo, senza VPN`, 'ok'], 'non attiva': [T`Download spento`, 'no'] }[S.vpn] || [T`VPN da scegliere`, ''];
  $('#stato').textContent = sx; $('#stato').className = 'stato ' + sc;
  $('#pausa').textContent = S.pausa ? T`Riprendi` : T`Pausa`;
  testo($('#h'), esc(h), true); testo($('#hs'), esc(hs), !v.some(t => t.stato === 'arriva'));
  $('#tutte').classList.toggle('via', S.pausa || cambiato() || v.filter(t => t.stato === 'nuova').length < 2);
  const guaio = !S.risponde ? T`Custode non risponde: questi dati potrebbero essere vecchi`
    : morto ? T`Il disco non risponde: download e condivisione sono fermi, e lo spazio non si può cambiare`
    : S.errori_disco ? T`Il disco ha segnato degli errori: potrebbe rompersi. Controllalo e tieni una copia di ciò che ti serve` : S.errore ? T`Problema: ${S.errore}` : '';
  $('#guaio').textContent = guaio; $('#guaio').hidden = !guaio;
  $('#disco').hidden = morto;
  if (!morto) { legenda(v); disegnaDisco(v, vivi); }
  disegnaElenco(v, vivi);
  disegnaSotto();
  disegnaPreferenze();
  disegnaSalva(v);
  st.onda = false;
}
function legenda(v = voci()) {
  if (libero() === null) return;
  const t = st.dallaBarra && v.find(x => x.id === st.hov), a = $('#l1'), o = somma(v), scarica = v.some(x => !x.mia || x.mancano);
  const parola = v.some(x => x.mia) ? T`di Custode` : S.provvisori ? T`provvisori` : T`scelti`;
  if (t) { cancelAnimationFrame(a._r); a.innerHTML = `<b>${esc(t.nome)}</b>, ${G(t.byte)}`; }
  else conta(a, o, x => `<b>${tondo(x)} GB</b> ${parola}`);
  conta($('#l2'), scala() - o, x => `<b>${tondo(x)} GB</b> ${scarica ? T`resterebbero liberi` : T`liberi sul disco`}`);
}

/* ---------- messaggi in basso ---------- */
function di(x, disfa) {
  const e = $('#detto');
  clearTimeout(timer); detto = disfa;
  e.querySelector('p').textContent = x;
  e.querySelector('button').hidden = !disfa;
  e.classList.add('su'); e.inert = false;
  const chiudi = () => { if (e.matches(':hover,:focus-within')) timer = setTimeout(chiudi, 1500); else zitto(); };
  timer = setTimeout(chiudi, disfa ? 6000 : 3500);
}
function zitto() {
  clearTimeout(timer); detto = null;
  $('#detto').classList.remove('su'); $('#detto').inert = true;
}

/* ---------- server ---------- */
const daServer = c => Object.values(CAMPI).map(n => Math.round(c[n] / GB)), partenza = () => daServer(S.impostazioni.partenza);
function rimetti(v) { [st.tot, st.lib, st.max] = v; st.avviso = {}; }
// Transmission conta qualche byte in più di SciOp: senza questo si partirebbe da -1%.
const entro = l => l.map(t => ({ ...t, mancano: Math.min(t.mancano, t.byte) }));
function prendi(s, forza) {
  const tieni = S && cambiato() && !forza;  // non butto via le modifiche che stai provando
  S = { ...s, custoditi: entro(s.custoditi), risponde: true };
  st.sal = daServer(s.impostazioni.valori);
  if (!tieni) rimetti(st.sal);
}
let coda = Promise.resolve(), inVolo = 0, giro = 0;
async function rileggi() {
  const mio = ++giro;
  try {
    const r = await fetch('/stato.json');
    if (!r.ok) throw Error(r.status);
    const s = await r.json();
    if (mio !== giro || inVolo || trascino) return;
    prendi(s);
  } catch {
    if (mio !== giro) return;
    if (!S) { $('#P').hidden = false; $('#h').textContent = T`Custode non risponde`; $('#hs').textContent = T`Riprovo tra un minuto.`; return; }
    S = { ...S, risponde: false };
  }
  disegna();
}
/* Un comando alla volta. Alla fine vale sempre lo stato che risponde il server. */
function manda(dati, fatto) {
  inVolo++; giro++;
  coda = coda.then(async () => {
    let r = null, problema = T`Custode non risponde, non ho cambiato niente`;
    try {
      const x = await fetch('/comando', { method: 'POST', body: new URLSearchParams(dati) });
      if (x.status === 401) problema = T`Serve la password, non ho cambiato niente`;
      else r = await x.json();
    } catch { /* problema è già scritto */ }
    inVolo--;
    if (/font|preferenze/.test(dati.azione)) leggiFonti();
    if (r) r.messaggio = dalServer(r.messaggio);
    if (!r) { di(problema); if (!inVolo) await rileggi(); return; }
    if (!r.ok) di(r.messaggio[0].toUpperCase() + r.messaggio.slice(1));
    else fatto?.(r.messaggio);
    if (!inVolo) { prendi(r.stato, r.ok && (dati.azione === 'salva' || dati.azione === 'ripristina')); disegna(); }
  });
}
/* Sposta subito le righe, senza aspettare la risposta. */
function sposta(ids, verso) {
  const pile = ['prossimi', 'in_attesa', 'rifiutati'], chi = pile.flatMap(p => S[p]).filter(t => ids.includes(t.id));
  S = { ...S, ...Object.fromEntries(pile.map(p => [p, [...S[p].filter(t => !ids.includes(t.id)), ...(p === verso ? chi : [])]])) };
}
const PILA = { approva: 'in_attesa', rifiuta: 'rifiutati', annulla: 'prossimi' };
function decidi(azione, ids) { sposta(ids, PILA[azione]); manda({ azione, id: ids.join(' ') }); }

/* ---------- mani ---------- */
const nomeDi = id => voci().find(t => t.id === id)?.nome ?? '';
D.addEventListener('click', e => {
  if (e.detail > 1 || !S) return;
  const b = e.target.closest('button'), r = e.target.closest('[data-r]');
  if (e.target.closest('a') || (!b && (!r || e.target.closest('.det')))) return;
  const d = b ? b.dataset : { va: r.dataset.r };
  if (clicFonti(d)) return;
  if (d.si) { zitto(); decidi('approva', [d.si]); }
  else if ('tutte' in d) {
    const ids = S.prossimi.map(t => t.id);
    st.onda = true;
    di(T`${ids.length} raccolte approvate`, () => decidi('annulla', ids));
    decidi('approva', ids);
  } else if (d.no) {
    if (st.sel === d.no) st.sel = null;
    di(T`${nomeDi(d.no)} rifiutata`, () => decidi('annulla', [d.no]));
    decidi('rifiuta', [d.no]);
  } else if (d.rip) { zitto(); decidi('annulla', [d.rip]); if (!S.rifiutati.length) st.rif = false; }
  else if (d.ferma || d.riparti) { manda({ azione: d.ferma ? 'ferma' : 'riparti', id: d.ferma || d.riparti }, di); return; }
  else if (d.ripensa) { manda({ azione: 'ripensa', id: d.ripensa }, di); return; }
  else if (d.conf) st.conf = d.conf;
  else if (d.noconf) st.conf = null;
  else if (d.via) { st.conf = st.sel = null; manda({ azione: 'togli', id: d.via }, di); }
  else if ('disfa' in d) { const f = detto; zitto(); f?.(); }
  else if ('rif' in d) st.rif = !st.rif;
  else if ('pausa' in d) { const azione = S.pausa ? 'riprendi' : 'pausa'; S = { ...S, pausa: !S.pausa }; manda({ azione }); }
  else if ('salva' in d) {
    const v = valori(), uguale = partenza().every((x, i) => x === v[i]);
    manda(uguale ? { azione: 'ripristina' } : { azione: 'salva', ...Object.fromEntries(Object.values(CAMPI).map((n, i) => [n, v[i]])) }, di);
    return;
  } else if ('annulla' in d) rimetti(st.sal);
  else if ('partenza' in d) rimetti(partenza());
  else if (d.va || d.s) {
    const id = d.va || d.s;
    st.conf = null; st.sel = st.sel === id && !d.s ? null : id;
    disegna();
    if (d.s) righe.get(id)?.scrollIntoView({ block: 'nearest', behavior: calmo.matches ? 'auto' : 'smooth' });
    return;
  } else return;
  disegna();
});
D.addEventListener('keydown', e => {
  if (e.key === 'Escape' && st.conf !== null) { st.conf = null; disegna(); }
  const i = e.target, k = i.dataset?.k;
  if (!k) return;
  if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
    e.preventDefault();
    regola(k, (k === 'max' ? massimo() : st[k]) + (e.key === 'ArrowUp' ? 1 : -1) * (e.shiftKey ? 10 : 1));
    i._lascia = true; disegna();
  } else if (e.key === 'Enter') i.blur();
});
/* passare sopra una riga accende il suo pezzo di disco, e viceversa */
D.addEventListener('pointerover', e => {
  if (e.pointerType === 'touch' || !S) return;
  const s = e.target.closest?.('[data-s]'), r = e.target.closest?.('[data-r]'), id = s?.dataset.s ?? r?.dataset.r ?? null;
  if (id === st.hov && !!s === st.dallaBarra) return;
  st.hov = id; st.dallaBarra = !!s;
  for (const [k, x] of segm) x.classList.toggle('vi', k === id || k === st.sel);
  for (const [k, x] of righe) x.classList.toggle('vi', !!s && k === id);
  legenda();
});
/* sopra una barra si legge il suo numero; fuori torna il massimo */
D.addEventListener('pointerover', e => {
  const q = e.target.closest?.('[data-q]'), g = q?.closest('.gr');
  for (const p of D.querySelectorAll('[data-riposo]')) p.textContent = g?.contains(p) ? q.dataset.q : p.dataset.riposo;
});
const limiti = k => {
  const tutto = scala() / GB;
  return { tot: [1, Math.floor(tutto - st.lib)], lib: [MINIMO_LIBERO, Math.floor(tutto - st.tot)], max: [1, st.tot] }[k];
};
function regola(k, x) {
  const [a, b] = limiti(k), y = Math.max(a, Math.min(b, Math.round(x) || 0));
  const con = { tot: T`, con ${st.lib} sempre liberi`, lib: T`, con ${st.tot} per Custode`, max: T`, quanto lo spazio per Custode` }[k];
  st.avviso[k] = y === Math.round(x) ? '' : x > b ? T`Al massimo ${b} GB${con}` : T`Almeno ${a} GB`;
  st[k] = y;
}
D.addEventListener('input', e => {
  const h = e.target.id, k = e.target.dataset.k;
  if (k) {
    const x = e.target.value.trim(), [a, b] = limiti(k);
    if (!/^\d+$/.test(x)) st.avviso[k] = x ? T`Solo numeri interi` : '';
    else if (+x >= a && +x <= b) regola(k, +x);
  } else if (h === 'hTot' || h === 'hLib') {
    regola(h === 'hTot' ? 'tot' : 'lib', h === 'hTot' ? +e.target.value : e.target.max - e.target.value);
    st.avviso = {}; trascino = true;
  } else return;
  disegna();
});
D.addEventListener('change', e => {
  const k = e.target.dataset.k;
  if (k) {
    const x = e.target.value.trim();
    if (/^\d+$/.test(x)) regola(k, +x); else st.avviso[k] = '';
    e.target._lascia = true;
  }
  trascino = false; disegna();
});
const senzaMoto = f => { const x = vivo; vivo = false; f(); vivo = x; D.body.classList.toggle('vivo', x); };
new ResizeObserver(() => senzaMoto(disegna)).observe(bar);
D.addEventListener('visibilitychange', () => { if (!D.hidden) rileggi(); });
setInterval(() => { if (!D.hidden && !inVolo && !trascino && st.conf === null) rileggi(); }, 60000);
/* Durante i download chiede solo i numeri che cambiano. */
setInterval(async () => {
  if (D.hidden || inVolo || trascino || !S?.custoditi.some(t => !t.completo)) return;
  const mio = giro;
  try {
    const a = await (await fetch('/avanzamento.json')).json();
    if (mio !== giro || inVolo || trascino) return;
    S = { ...S, spazio: { ...S.spazio, libero_sul_disco: a.libero }, custoditi: entro(S.custoditi.map(t => ({ ...t, ...a.torrent[t.id] }))) };
    disegna();
  } catch { /* se Custode è spento lo dice rileggi() */ }
}, 3000);
zitto();
leggiFonti();
Promise.all([rileggi(), D.fonts.ready]).then(() => { senzaMoto(disegna); requestAnimationFrame(() => { vivo = true; D.body.classList.add('vivo'); }); });

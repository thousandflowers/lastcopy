/* Tre domande per trovare quale archivio adottare. I conti si fanno qui, sull'elenco vero delle fonti. */
const QUANTE = 3;
const primoTema = (f, temi) => f.argomenti.find(a => !temi.length || temi.includes(a));

/* Quanti torrent rari ci stanno, a occhio: del catalogo conosco solo il totale e quanti sono. */
const entrano = (f, spazio) => f.rari_gb <= spazio ? f.rari : Math.floor(spazio / (f.rari_gb / f.rari));
const ORDINI = {
  rischio: (a, b) => b.rari / b.torrent - a.rari / a.torrent || b.entrano - a.entrano || b.rari_gb - a.rari_gb,
  intero: (a, b) => b.rari_gb - a.rari_gb || b.rari - a.rari,
};
/* Le fonti adatte, la migliore per prima. Finché si può, una per argomento. */
function scegli(fonti, { temi, spazio, modo }) {
  const adatte = fonti.filter(f => f.rari > 0 && f.torrent > 0 && !f.vietata && !f.sensibile && primoTema(f, temi))
    .map(f => ({ ...f, entrano: entrano(f, spazio), tema: primoTema(f, temi) }))
    .filter(f => modo === 'intero' ? f.rari_gb <= spazio : f.entrano > 0)
    .sort((a, b) => a.accesa - b.accesa || ORDINI[modo](a, b) || a.nome.localeCompare(b.nome));
  const visti = new Set, prime = adatte.filter(f => !visti.has(f.tema) && visti.add(f.tema));
  return [...prime, ...adatte.filter(f => !prime.includes(f))].slice(0, QUANTE);
}
if (typeof module !== 'undefined') module.exports = { scegli };

if (typeof document !== 'undefined') {
  const $ = q => document.querySelector(q), modulo = $('#domande'), passi = [...document.querySelectorAll('fieldset')];
  const esc = x => String(x).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
  const pl = (n, uno, molti) => `${n} ${n === 1 ? uno : molti}`;
  let fonti = [], argomenti = [], passo = 0;

  const risposte = () => {
    const d = new FormData(modulo);
    return { temi: d.getAll('tema'), spazio: +d.get('spazio'), modo: d.get('modo') };
  };
  const peso = gb => gb ? `${gb.toLocaleString('it-IT')} GB` : 'meno di 0,1 GB';
  function perche(f, spazio) {
    const rari = f.torrent === 1 ? 'Il suo unico torrent è raro' : f.rari === f.torrent ? `Tutti i suoi ${f.torrent} torrent sono rari` : `${pl(f.rari, 'torrent raro', 'torrent rari')} su ${f.torrent}`;
    return `${rari}, ${peso(f.rari_gb)}. ${f.entrano >= f.rari ? `Nei tuoi ${spazio} GB ${f.rari === 1 ? 'ci sta' : 'ci stanno tutti'}.` : `Nei tuoi ${spazio} GB ne ${f.entrano === 1 ? 'entra circa 1' : `entrano circa ${f.entrano}`}.`}`;
  }
  const carta = (f, spazio) => `<li><p class="m">${esc(argomenti.find(a => a.id === f.tema)?.nome ?? '')}</p><h2>${esc(f.nome)}</h2>${f.descrizione ? `<p class="d">${esc(f.descrizione)}</p>` : ''}<p>${perche(f, spazio)}</p>
    <div class="az">${f.accesa ? '<span class="gia">Già adottato</span>' : `<button class="b p" type="button" data-adotta="${esc(f.id)}">Adotta con Custode</button>`}<a class="b" href="${esc(f.link)}" target="_blank" rel="noreferrer">Apri su ${esc(f.da)}</a></div><p class="dopo" role="status"></p></li>`;
  /* Accendere una fonte non basta se Custode non ha posto: meglio dirlo subito. */
  function eOra(f, s) {
    const GB = 1e9, medio = f.rari_gb / f.rari, limite = s.impostazioni.valori.massimo_per_torrent / GB;
    const resta = Math.max(0, Math.floor((s.spazio.massimo - s.spazio.occupato_o_promesso) / GB));
    if (medio > limite) return `Fonte accesa, ma i suoi torrent pesano circa ${Math.round(medio)} GB e il limite di Custode è ${Math.round(limite)} GB l'uno. Si cambia in Spazio.`;
    if (medio > resta) return `Fonte accesa, ma a Custode restano ${resta} GB. Per farla entrare aumenta il suo spazio.`;
    return s.modalita === 'automatico' ? 'Fonte accesa. Custode scarica da solo quando è il momento.' : 'Fonte accesa. Le prime proposte arrivano in circa un giorno, e prima di scaricare ti chiede il sì.';
  }

  function mostra(n, fuoco = true) {
    passo = n;
    const fine = n === passi.length;
    passi.forEach((p, i) => { p.hidden = i !== n; });
    $('#conto').textContent = fine ? 'Risultato' : `Domanda ${n + 1} di ${passi.length}`;
    $('#indietro').hidden = !n; $('#avanti').hidden = fine; $('#esito').hidden = !fine;
    $('#indietro').textContent = fine ? 'Cambia risposte' : 'Indietro';
    $('#avanti').textContent = n === passi.length - 1 ? 'Vedi quali' : 'Avanti';
    if (fine) esito();
    if (fuoco) (fine ? $('#esito h1') : passi[n].querySelector('legend')).focus();
  }
  function esito() {
    const r = risposte(), scelte = scegli(fonti, r);
    $('#esito h1').textContent = scelte.length ? `${pl(scelte.length, 'archivio', 'archivi')} per te` : 'Niente di adatto, per ora';
    $('#esito ul').innerHTML = scelte.map(f => carta(f, r.spazio)).join('');
    $('#nota').textContent = scelte.length ? 'Senza Custode puoi adottare lo stesso: apri il sito, scarica il torrent e lascia acceso il programma che lo condivide.'
      : 'Prova con più spazio, con altri argomenti, o scegliendo quello più a rischio.';
  }
  async function adotta(b) {
    const detto = b.closest('li').querySelector('.dopo'), id = b.dataset.adotta;
    b.disabled = true; detto.textContent = 'Un momento';
    let testo = 'Lampone non risponde, non ho cambiato niente';
    try {
      const r = await fetch('/comando', { method: 'POST', body: new URLSearchParams({ azione: 'fonte', id, accesa: 'si' }) });
      if (r.status === 401) testo = 'Serve la password di Custode, non ho cambiato niente';
      else {
        const x = await r.json();
        testo = x.messaggio;
        if (x.ok) {
          testo = eOra(fonti.find(f => f.id === id), x.stato);
          fonti = fonti.map(f => f.id === id ? { ...f, accesa: true } : f);
          b.outerHTML = '<span class="gia">Adottato</span>';
        }
      }
    } catch { /* testo è già scritto */ }
    b.disabled = false; detto.textContent = testo;
  }
  modulo.addEventListener('submit', e => { e.preventDefault(); mostra(passo + 1); });
  $('#indietro').addEventListener('click', () => mostra(passo === passi.length ? 0 : passo - 1));
  document.addEventListener('click', e => { const b = e.target.closest('[data-adotta]'); if (b) adotta(b); });

  Promise.all(['/fonti.json', '/argomenti.json'].map(x => fetch(x).then(r => r.ok ? r.json() : Promise.reject(r.status)))).then(([f, a]) => {
    fonti = f;
    // Solo gli argomenti in cui oggi c'è qualcosa di raro da salvare.
    argomenti = a.filter(x => f.some(y => y.rari > 0 && !y.vietata && !y.sensibile && y.argomenti.includes(x.id)));
    $('#temi').innerHTML = argomenti.map(x => `<label><input type="checkbox" name="tema" value="${esc(x.id)}"><span>${esc(x.nome)}</span></label>`).join('');
    modulo.hidden = false;
    mostra(0, false);
  }).catch(() => { $('#conto').textContent = 'Lampone non risponde. Riprova tra un minuto.'; });
}

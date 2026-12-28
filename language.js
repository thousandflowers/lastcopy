/* La lingua della pagina. La frase italiana fa da chiave: web.py mette PAROLE, da lingue.json, prima di questo file. */
const LINGUE = { it: ['Italiano', 'it-IT'], en: ['English', 'en-GB'], zh: ['中文', 'zh-CN'], ru: ['Русский', 'ru-RU'] };
const lingua = (() => {
  let scelta = null;
  try { scelta = localStorage.getItem('lingua'); } catch { /* memoria spenta: vale quella del browser */ }
  return [scelta, ...navigator.languages.map(l => l.slice(0, 2).toLowerCase())].find(l => Object.hasOwn(LINGUE, l)) ?? 'en';
})();
const LOCALE = LINGUE[lingua][1], COLONNA = ['en', 'zh', 'ru'].indexOf(lingua), FORME = new Intl.PluralRules(LOCALE);
const parola = k => (COLONNA < 0 ? k : PAROLE[k]?.[COLONNA]) ?? k;
const metti = (frase, valori) => frase.replace(/\{(\d)\}/g, (_, i) => valori[i]);
/* T`Scaricati ${a} su ${b}` cerca "Scaricati {0} su {1}". */
const T = (pezzi, ...valori) => metti(parola(pezzi.reduce((a, p, i) => `${a}{${i - 1}}${p}`)), valori);
/* Il numero con la parola giusta. L'inglese ha due forme, il russo tre, il cinese una. */
function pl(n, uno, molti) {
  const forme = parola(`${uno}|${molti}`).split('|'), quale = { one: 0, few: 1, many: 2, other: 1 }[FORME.select(n)];
  return `${n} ${forme[Math.min(quale, forme.length - 1)]}`;
}
/* Le frasi del server arrivano già scritte in italiano, con dentro i numeri. */
const FRASI = COLONNA < 0 ? [] : Object.keys(PAROLE).filter(k => /\{0\}.*[a-z]{5}|[a-z]{5}.*\{0\}/.test(k))
  .map(k => [k, new RegExp(`^${k.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\{\d\}/g, '(.+)')}$`)]);
function dalServer(x) {
  if (COLONNA < 0 || Object.hasOwn(PAROLE, x)) return parola(x);
  for (const [k, forma] of FRASI) {
    const m = forma.exec(x);
    if (m) return metti(parola(k), m.slice(1).map(dalServer));
  }
  return x;
}
/* I nomi e le descrizioni scritti da Custode sono in italiano. Quelli dei siti e quelli dati da te restano come sono. */
const nomeTradotto = f => ({ ...f, nome: dalServer(f.nome), titolo: dalServer(f.titolo ?? ''), descrizione: parola(f.descrizione) });
/* I testi già scritti nell'HTML. */
function traduciPagina() {
  document.documentElement.lang = LOCALE;
  document.title = parola(document.title);
  const giro = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (giro.nextNode()) {
    const x = giro.currentNode.data, t = x.trim();
    if (t) giro.currentNode.data = x.replace(t, () => parola(t));
  }
  for (const a of ['aria-label', 'placeholder']) for (const e of document.querySelectorAll(`[${a}]`)) e.setAttribute(a, parola(e.getAttribute(a)));
  const s = document.querySelector('#lingua');
  s.innerHTML = Object.entries(LINGUE).map(([k, [nome]]) => `<option value="${k}" lang="${k}">${nome}</option>`).join('');
  s.value = lingua;
  s.addEventListener('change', e => { e.stopPropagation(); try { localStorage.setItem('lingua', s.value); } catch { /* resta quella del browser */ } location.reload(); });
}
traduciPagina();

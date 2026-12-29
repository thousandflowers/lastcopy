/* The language of the page. The English sentence is the key: web.py puts PHRASES, from languages.json, before this file. */
const LANGUAGES = { en: ['English', 'en-GB'], it: ['Italiano', 'it-IT'], zh: ['中文', 'zh-CN'], ru: ['Русский', 'ru-RU'] };
const language = (() => {
  let choice = null;
  try { choice = localStorage.getItem('language'); } catch { /* storage is off: the browser's language counts */ }
  return [choice, ...navigator.languages.map(l => l.slice(0, 2).toLowerCase())].find(l => Object.hasOwn(LANGUAGES, l)) ?? 'en';
})();
const LOCALE = LANGUAGES[language][1], COLUMN = ['it', 'zh', 'ru'].indexOf(language), FORMS = new Intl.PluralRules(LOCALE);
const tr = k => (COLUMN < 0 ? k : PHRASES[k]?.[COLUMN]) ?? k;
/* A number never leaves its unit alone on the next line. */
const insert = (phrase, values) => phrase.replace(/\{(\d)\}/g, (_, i) => values[i]).replace(/(\d) (?=[GM]B)/g, '$1\u00a0');
/* T`Downloaded ${a} of ${b}` looks up "Downloaded {0} of {1}". */
const T = (pieces, ...values) => insert(tr(pieces.reduce((a, p, i) => `${a}{${i - 1}}${p}`)), values);
/* The number with the right word. English and Italian have two forms, Russian three, Chinese one. */
function pl(n, one, many) {
  const forms = tr(`${one}|${many}`).split('|'), which = { one: 0, few: 1, many: 2, other: 1 }[FORMS.select(n)];
  return `${n.toLocaleString(LOCALE)} ${forms[Math.min(which, forms.length - 1)]}`;
}
/* The server's sentences arrive already written in English, with the numbers inside. */
const PATTERNS = COLUMN < 0 ? [] : Object.keys(PHRASES).filter(k => /\{0\}.*[a-z]{5}|[a-z]{5}.*\{0\}/.test(k))
  .map(k => [k, new RegExp(`^${k.replace(/[.*+?^$()|[\]\\]/g, '\\$&').replace(/\{\d\}/g, '(.+)')}$`)]);
function translateServer(x) {
  if (COLUMN < 0 || Object.hasOwn(PHRASES, x)) return tr(x);
  for (const [k, pattern] of PATTERNS) {
    const m = pattern.exec(x);
    if (m) return insert(tr(k), m.slice(1).map(translateServer));
  }
  return x;
}
/* Names and descriptions written by Lastcopy are in English. Those of the sites and of the user stay as they are. */
const translated = f => ({ ...f, name: translateServer(f.name), title: translateServer(f.title ?? ''), description: tr(f.description) });
/* The texts already written in the HTML. */
function translatePage() {
  document.documentElement.lang = LOCALE;
  document.title = tr(document.title);
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const x = walker.currentNode.data, t = x.trim();
    if (t) walker.currentNode.data = x.replace(t, () => tr(t));
  }
  for (const a of ['aria-label', 'placeholder']) for (const e of document.querySelectorAll(`[${a}]`)) e.setAttribute(a, tr(e.getAttribute(a)));
  const s = document.querySelector('#language');
  s.innerHTML = Object.entries(LANGUAGES).map(([k, [name]]) => `<option value="${k}" lang="${k}">${name}</option>`).join('');
  s.value = language;
  s.addEventListener('change', e => { e.stopPropagation(); try { localStorage.setItem('language', s.value); } catch { /* the browser's one stays */ } location.reload(); });
}
translatePage();

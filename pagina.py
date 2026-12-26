"""Dal dizionario di stato all'HTML. Ogni testo che arriva da SciOp passa da escape()."""
from html import escape

from cervello import gb
from config import GB, LIBERI_ALMENO

STILE = """
:root{color-scheme:light dark;--f:#f4f3ef;--r:#fff;--t:#23221f;--s:#6b6963;--l:#e4e2db;--a:#2f6b4f}
@media(prefers-color-scheme:dark){:root{--f:#171715;--r:#21211e;--t:#ecebe6;--s:#a19f97;--l:#34332f;--a:#8fcfae}}
*{box-sizing:border-box}body{margin:0;background:var(--f);color:var(--t);font:16px/1.5 system-ui,sans-serif}
main{max-width:1080px;margin:auto;padding:28px 16px 48px;display:grid;gap:14px;
grid-template-columns:repeat(auto-fit,minmax(min(100%,230px),1fr))}
header,.largo{grid-column:1/-1}header{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
h1{font-size:1.7rem;margin:0;flex:1}h2{font-size:1rem;margin:0 0 10px}p{margin:4px 0}
section{background:var(--r);border:1px solid var(--l);border-radius:18px;padding:18px;min-width:0}
.n{font-size:1.6rem;font-weight:600;font-variant-numeric:tabular-nums}.s{color:var(--s);font-size:.9rem}
.voci{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr))}
.voce{border:1px solid var(--l);border-radius:14px;padding:14px;overflow-wrap:anywhere;transition:border-color .15s}
.voce:hover{border-color:var(--a)}a{color:inherit;text-underline-offset:3px}
form{display:inline-block;margin:8px 6px 0 0}header form{margin:0}
button{font:inherit;min-height:44px;padding:8px 16px;border-radius:12px;border:1px solid var(--l);
background:transparent;color:var(--t);cursor:pointer}button:hover{border-color:var(--a)}
.p{background:var(--a);color:var(--r);border-color:var(--a)}:focus-visible{outline:3px solid var(--a);outline-offset:2px}
summary{cursor:pointer;font-weight:600;min-height:28px}details .voci{margin-top:12px}
.c{display:grid;grid-template-columns:1fr 130px;gap:4px 14px;align-items:center;margin:0 0 14px}
#imp form{display:block;margin:0}.c label{grid-column:1/-1}
input{font:inherit;color:inherit;accent-color:var(--a);min-height:44px;width:100%}
input[type=number]{background:transparent;border:1px solid var(--l);border-radius:12px;padding:8px 12px}
#effetto{border-top:1px solid var(--l);margin:14px 0 4px;padding-top:14px}
#effetto ul{margin:6px 0;padding-left:20px}
button:disabled{opacity:.45;cursor:default}
"""


def _bottone(azione, testo, id_="", primo=False):
    return (f'<form method="post" action="/comando"><input type="hidden" name="azione" value="{azione}">'
            f'<input type="hidden" name="id" value="{escape(id_)}">'
            f'<button{" class=p" if primo else ""}>{testo}</button></form>')


def _voce(v, *righe, bottoni=""):
    return (f'<div class="voce"><a href="{escape(v["link"])}" rel="noreferrer"><b>{escape(v["nome"])}</b></a>'
            f'<p class="s">{escape(v["raccolta"])} · {gb(v["byte"])}</p>'
            + "".join(f"<p>{escape(r)}</p>" for r in righe if r) + bottoni + "</div>")


def _gruppo(titolo, voci, vuoto):
    corpo = f'<div class="voci">{"".join(voci)}</div>' if voci else f'<p class="s">{escape(vuoto)}</p>'
    return f'<section class="largo"><h2>{titolo}</h2>{corpo}</section>'


def _chiuso(titolo, voci):
    return (f'<section class="largo"><details><summary>{titolo} ({len(voci)})</summary>'
            f'<div class="voci">{"".join(voci)}</div></details></section>') if voci else ""


def _riquadro(titolo, numero, sotto):
    return f'<section><h2>{titolo}</h2><div class="n">{escape(numero)}</div><p class="s">{escape(sotto)}</p></section>'


def _quando(iso):
    return f"{iso[8:10]}/{iso[5:7]} alle {iso[11:16]}" if iso else "mai"


def _custodito(v):
    altri = v["altri_custodi"]
    chi = "Non so quanti altri lo custodiscono" if altri is None else (
        "Lo custodisce un'altra persona" if altri == 1 else f"Lo custodiscono altre {altri} persone")
    return _voce(v, f"Da {v['giorni']} giorni, {'completo' if v['completo'] else 'in arrivo'}", chi,
                 f"Caricati {gb(v['caricati'])}",
                 bottoni=_bottone("lascia", "Lascia, è al sicuro", v["id"], True) if v["chiede_di_lasciare"] else "")


def _altri(n):
    if n is None:
        return "Non so quanti altri lo hanno"
    quanti = ("Nessun altro lo ha completo" if n == 0 else "C'è un'altra copia completa" if n == 1
              else f"Ci sono altre {n} copie complete")
    return quanti + (". Attenzione: è tra le ultime tre" if n < 3 else "")


def anteprima(a):
    """Il riquadro con l'effetto dei valori non ancora salvati."""
    p = [f"<p><b>Resterebbero liberi {gb(a['libero_dopo'])}</b> sul disco, a download finiti.</p>"]
    if a["sotto_minimo"]:
        p.append("<p>Il disco è già sotto il minimo libero: non scaricherei niente.</p>")
    elif a["possibili"] < a["massimo"]:
        p.append(f"<p>Con il disco di adesso Custode arriva al massimo a {gb(a['possibili'])}.</p>")
    if a["da_lasciare"]:
        p.append(f"<p><b>Custode occupa già {gb(a['occupato'])}.</b> Per rientrare lascerei questi, "
                 "ma solo dopo il tuo sì:</p><ul>"
                 + "".join(f"<li>{escape(s['nome'])}, {gb(s['byte'])}</li>" for s in a["da_lasciare"]) + "</ul>")
    if a["piano"]:
        p.append(f"<p><b>Torrent nuovi che ci starebbero: {len(a['piano'])}</b>, {gb(a['presi'])} in tutto.</p><ul>"
                 + "".join(f"<li>{escape(c['nome'])}, {gb(c['byte'])}, {c['seeder']} seeder, "
                           f"{c['attesa']} in attesa</li>" for c in a["piano"]) + "</ul>")
    else:
        p.append("<p>Non ci starebbe nessun torrent nuovo.</p>")
    if a["provvisoria"]:
        p.append('<p class="s">Elenco provvisorio, dai numeri di adesso: la scelta vera arriva dopo 24 ore.</p>')
    if a["vecchia"]:
        p.append('<p class="s">SciOp non risponde: i numeri dei seeder sono vecchi.</p>')
    return "".join(p)


def _cursore(nome, testo, valore, minimo, massimo):
    limiti = f'min="{minimo}" max="{massimo}" step="1" value="{valore}"'
    return (f'<div class="c"><label for="{nome}">{testo}</label>'
            f'<input type="range" {limiti} aria-label="{testo}, cursore" data-per="{nome}">'
            f'<input type="number" {limiti} id="{nome}" name="{nome}" required inputmode="numeric"></div>')


def _impostazioni(i):
    if i["capienza_disco"] is None:
        return _gruppo("Impostazioni", [], "Il disco non risponde: per ora non si possono cambiare.")
    v, disco = {k: b // GB for k, b in i["valori"].items()}, i["capienza_disco"] // GB
    da = i["partenza"]
    return ('<section class="largo" id="imp"><h2>Impostazioni</h2><form method="post" action="/comando">'
            '<input type="hidden" name="azione" value="salva">'
            + _cursore("massimo_totale", "Spazio massimo di Custode, in GB", v["massimo_totale"], 1,
                       disco - LIBERI_ALMENO)
            + _cursore("liberi_minimi", "Spazio da lasciare sempre libero sul disco, in GB", v["liberi_minimi"],
                       LIBERI_ALMENO, disco - 1)
            + _cursore("massimo_per_torrent", "Massimo per un singolo torrent, in GB", v["massimo_per_torrent"], 1,
                       disco - LIBERI_ALMENO)
            + '<div id="effetto" aria-live="polite"></div><button class="p" id="salva">Salva</button></form>'
            + (_bottone("ripristina", "Torna ai valori di partenza") if i["cambiate"] else "")
            + f'<p class="s">Valori di partenza: {gb(da["massimo_totale"])} per Custode, '
            f'{gb(da["liberi_minimi"])} liberi, {gb(da["massimo_per_torrent"])} per torrent.</p>'
            '<script src="/impostazioni.js"></script></section>')


SCRIPT = """
const f = document.querySelector('#imp form'), e = document.getElementById('effetto'),
  b = document.getElementById('salva');
let attesa, giro = 0;
async function mostra() {
  const mio = ++giro;
  try {
    const r = await fetch('/anteprima?' + new URLSearchParams(new FormData(f)));
    const t = await r.text();
    if (mio !== giro) return;
    e.innerHTML = t;
    b.disabled = !r.ok;
  } catch { if (mio === giro) e.textContent = 'Lampone non risponde.'; }
}
f.addEventListener('input', x => {
  const c = x.target, n = c.dataset.per;
  if (n) document.getElementById(n).value = c.value;
  else f.querySelector(`[data-per="${c.id}"]`).value = c.value;
  b.disabled = true;
  giro++;
  clearTimeout(attesa);
  attesa = setTimeout(mostra, 250);
});
b.disabled = true;
mostra();
"""


def html(s, messaggio=""):
    sp = s["spazio"]
    libero = "disco non trovato" if sp["libero_sul_disco"] is None else gb(sp["libero_sul_disco"])
    if s["prossimi"]:
        vuoto = ""
    elif s["prime_scelte_dal"]:
        vuoto = f"Sto osservando. Le prime scelte arrivano dopo il {_quando(s['prime_scelte_dal'])}."
    else:
        vuoto = "Nessun torrent adatto adesso."
    attesa = lambda v: f"{v['in_attesa']} in attesa"
    parti = [
        f'<header><h1>Custode</h1>'
        f'{_bottone("riprendi", "Riparti", primo=True) if s["pausa"] else _bottone("pausa", "Pausa")}</header>',
        f'<section class="largo" role="status">{escape(messaggio)}</section>' if messaggio else "",
        f'<section class="largo"><h2>Problema</h2><p>{escape(s["errore"])}</p></section>' if s["errore"] else "",
        _riquadro("VPN", s["vpn"].capitalize(), "Va tutto" if s["vpn"] == "attiva" else "Non scarico e non condivido"),
        _riquadro("Spazio di Custode", gb(sp["occupato_o_promesso"]), f"su {gb(sp['massimo'])}"),
        _riquadro("Libero sul disco", libero, f"mi fermo sotto {gb(sp['minimo_libero'])}"),
        _riquadro("Caricato", gb(s["caricati_in_tutto"]), "in tutto"),
        _riquadro("Letture di SciOp", str(s["letture"]), f"ultima il {_quando(s['ultima_lettura'])}"),
        _gruppo("I prossimi, e perché",
                [_voce(v, v["perche"], bottoni=_bottone("approva", "Approva", v["id"], True)
                       + _bottone("rifiuta", "Rifiuta", v["id"])) for v in s["prossimi"]], vuoto),
        _gruppo("Occupo troppo spazio: lascerei questi, aspetto il tuo sì",
                [_voce(v, _altri(v["altri_custodi"]),
                       "Hai detto sì, lo lascio appena posso" if v["detto_si"] else "",
                       bottoni="" if v["detto_si"] else _bottone("lascia", "Sì, lascia", v["id"], True))
                 for v in s["da_lasciare_per_spazio"]], "") if s["da_lasciare_per_spazio"] else "",
        _gruppo("Approvati", [_voce(v, v["stato"][0].upper() + v["stato"][1:], bottoni=_bottone("annulla", "Annulla", v["id"]))
                              for v in s["in_attesa"]], "") if s["in_attesa"] else "",
        _gruppo("Sto custodendo", [_custodito(v) for v in s["custoditi"]], "Ancora niente."),
        _gruppo("Lasciati, ormai al sicuro", [_voce(v, f"Lasciato il {_quando(v['quando'])}")
                                              for v in s["lasciati"]], "Ancora niente."),
        _impostazioni(s["impostazioni"]),
        _chiuso("Troppo grandi, con un solo seeder", [_voce(v, attesa(v)) for v in s["troppo_grandi"]]),
        _chiuso("Senza nessun seeder", [_voce(v, attesa(v)) for v in s["senza_seeder"]]),
        _chiuso("Rinunciati, download fermo", [_voce(v) for v in s["rinunciati"]]),
        _chiuso("Rifiutati", [_voce(v, bottoni=_bottone("annulla", "Annulla", v["id"])) for v in s["rifiutati"]]),
    ]
    return ('<!doctype html><html lang="it"><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>Custode</title><style>{STILE}</style>'
            f'<main>{"".join(parti)}</main></html>')

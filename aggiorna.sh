#!/bin/sh
# Porta Custode all'ultima versione: sudo custode-aggiorna
# Se la versione nuova non parte, rimette da solo quella di prima.
# Con "-" legge la versione da un archivio tar in ingresso, invece che da GitHub.
set -eu
REPO=thousandflowers/custode
ADESSO=/opt/custode/sorgente  # il codice intero installato adesso, lo lascia installa.sh

versione() { sed -n 's/^VERSIONE = "\([^"]*\)".*/\1/p' "$1/config.py"; }

# La pagina deve rispondere 3 volte di fila: un servizio che cade e riparte non conta come acceso.
funziona() {
  bene=0
  for _ in $(seq 30); do
    sleep 2
    if systemctl is-active -q custode && { [ "$SCARICAVA" = no ] || systemctl is-active -q custode-scarica; } &&
      python3 -c 'import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=5)' "$PAGINA/stato.json" 2>/dev/null; then
      bene=$((bene + 1))
      [ "$bene" -lt 3 ] || return 0
    else
      bene=0
    fi
  done
  return 1
}

# Tutto in una funzione: installa.sh sostituisce questo file mentre gira.
principale() {
  [ "$(id -u)" = 0 ] || { echo "Serve sudo: sudo custode-aggiorna"; exit 1; }
  [ -e "$ADESSO/installa.sh" ] || { echo "Custode non è installato, o è più vecchio della 0.2.0: usa installa.sh."; exit 1; }
  LAVORO=$(mktemp -d)
  trap 'rm -rf "$LAVORO"' EXIT
  mkdir "$LAVORO/nuova"
  if [ "${1:-}" = - ]; then
    cat > "$LAVORO/nuova.tar"
  else
    python3 - "$REPO" "$LAVORO/nuova.tar" <<'PY' || exit 1
import json, sys, urllib.request
repo, dove = sys.argv[1:]
def apri(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "custode"}), timeout=60)
try:
    with apri(f"https://api.github.com/repos/{repo}/releases/latest") as r:
        url = json.load(r)["tarball_url"]
    with apri(url) as r, open(dove, "wb") as f:
        f.write(r.read())
except (OSError, ValueError, KeyError) as e:
    sys.exit(f"Non riesco a scaricare l'ultima versione da GitHub ({e}). Non ho cambiato niente.")
PY
  fi
  # Anche un archivio troncato si ferma qui.
  tar -xf "$LAVORO/nuova.tar" -C "$LAVORO/nuova" --strip-components=1 --no-same-owner 2>/dev/null && [ -e "$LAVORO/nuova/installa.sh" ] && [ -n "$(versione "$LAVORO/nuova")" ] || { echo "Questo non è Custode. Non ho cambiato niente."; exit 1; }
  prima=$(versione "$ADESSO") nuova=$(versione "$LAVORO/nuova")
  if [ "$prima" = "$nuova" ]; then
    echo "Hai già l'ultima versione, la $prima."
    exit 0
  fi

  cp -a "$ADESSO" "$LAVORO/prima"
  VALORI=$(cd "$ADESSO" && python3 -B prepara.py valori /etc/custode/custode.conf)
  eval "$VALORI"
  PAGINA="http://$INDIRIZZO:$PORTA"
  SCARICAVA=no
  ! systemctl is-active -q custode-scarica || SCARICAVA=si

  echo "Passo dalla $prima alla $nuova..."
  if sh "$LAVORO/nuova/installa.sh" > "$LAVORO/registro" 2>&1 && funziona; then
    echo "Fatto: Custode $nuova funziona. $PAGINA"
    echo "Cosa cambia: https://github.com/$REPO/blob/main/CHANGELOG.md"
    exit 0
  fi
  tail -5 "$LAVORO/registro"
  journalctl -u custode -n 5 -o cat --no-pager
  echo "La $nuova non funziona, rimetto la $prima..."
  if sh "$LAVORO/prima/installa.sh" > "$LAVORO/registro" 2>&1 && funziona; then
    echo "Sei di nuovo alla $prima, tutto acceso. Non hai perso niente."
  else
    tail -5 "$LAVORO/registro"
    echo "Non riparte nemmeno la $prima. Guarda: journalctl -u custode -n 30"
  fi
  exit 1
}
principale "$@"

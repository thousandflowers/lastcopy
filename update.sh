#!/bin/sh
# Brings Lastcopy to the latest version: sudo lastcopy-update
# If the new version does not start, it puts the previous one back by itself.
# With "-" it reads the version from a tar archive on standard input, instead of GitHub.
set -eu
REPO=thousandflowers/lastcopy
CURRENT=/opt/lastcopy/source  # the whole code installed now, left here by install.sh

# Messages: in Italian if the terminal is in Italian, otherwise in English.
say() { case "${LC_ALL:-${LANG:-}}" in it*) echo "$2" ;; *) echo "$1" ;; esac; }
version() { sed -n 's/^VERSION = "\([^"]*\)".*/\1/p' "$1/config.py"; }

# The page must answer 3 times in a row: a service that crashes and restarts does not count as running.
works() {
  good=0
  for _ in $(seq 30); do
    sleep 2
    if systemctl is-active -q lastcopy && { [ "$WAS_DOWNLOADING" = no ] || systemctl is-active -q lastcopy-download; } &&
      python3 -c 'import sys, urllib.request; urllib.request.urlopen(sys.argv[1], timeout=20)' "$PAGE/state.json" 2>/dev/null; then
      good=$((good + 1))
      [ "$good" -lt 3 ] || return 0
    else
      good=0
    fi
  done
  return 1
}

# All in one function: install.sh replaces this file while it runs.
main() {
  [ "$(id -u)" = 0 ] || { say "This needs sudo: sudo lastcopy-update" "Serve sudo: sudo lastcopy-update"; exit 1; }
  [ -e "$CURRENT/install.sh" ] || { say "Lastcopy is not installed: use install.sh." "Lastcopy non è installato: usa install.sh."; exit 1; }
  WORK=$(mktemp -d)
  trap 'rm -rf "$WORK"' EXIT
  mkdir "$WORK/new"
  if [ "${1:-}" = - ]; then
    cat > "$WORK/new.tar"
  else
    python3 - "$REPO" "$WORK/new.tar" <<'PY' || { say "Cannot download the latest version from GitHub. Nothing was changed." "Non riesco a scaricare l'ultima versione da GitHub. Non ho cambiato niente."; exit 1; }
import json, sys, urllib.request
repo, target = sys.argv[1:]
def fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "lastcopy"}), timeout=60)
try:
    with fetch(f"https://api.github.com/repos/{repo}/releases/latest") as r:
        url = json.load(r)["tarball_url"]
    with fetch(url) as r, open(target, "wb") as f:
        f.write(r.read())
except (OSError, ValueError, KeyError) as e:
    sys.exit(f"GitHub: {e}")
PY
  fi
  # A truncated archive stops here too.
  tar -xf "$WORK/new.tar" -C "$WORK/new" --strip-components=1 --no-same-owner 2>/dev/null && [ -e "$WORK/new/install.sh" ] && [ -n "$(version "$WORK/new")" ] || { say "This is not Lastcopy. Nothing was changed." "Questo non è Lastcopy. Non ho cambiato niente."; exit 1; }
  before=$(version "$CURRENT") new=$(version "$WORK/new")
  if [ "$before" = "$new" ]; then
    say "You already have the latest version, $before." "Hai già l'ultima versione, la $before."
    exit 0
  fi

  cp -a "$CURRENT" "$WORK/before"
  VALUES=$(cd "$CURRENT" && python3 -B prepare.py values /etc/lastcopy/lastcopy.conf)
  eval "$VALUES"
  PAGE="http://$ADDRESS:$PORT"
  WAS_DOWNLOADING=no
  ! systemctl is-active -q lastcopy-download || WAS_DOWNLOADING=yes

  say "Going from $before to $new..." "Passo dalla $before alla $new..."
  if sh "$WORK/new/install.sh" > "$WORK/log" 2>&1 && works; then
    say "Done: Lastcopy $new works. $PAGE" "Fatto: Lastcopy $new funziona. $PAGE"
    say "What changed: https://github.com/$REPO/blob/main/CHANGELOG.md" "Cosa cambia: https://github.com/$REPO/blob/main/CHANGELOG.md"
    exit 0
  fi
  tail -5 "$WORK/log"
  journalctl -u lastcopy -n 5 -o cat --no-pager
  say "$new does not work, putting $before back..." "La $new non funziona, rimetto la $before..."
  if sh "$WORK/before/install.sh" > "$WORK/log" 2>&1 && works; then
    say "You are back on $before, everything is running. Nothing was lost." "Sei di nuovo alla $before, tutto acceso. Non hai perso niente."
  else
    tail -5 "$WORK/log"
    say "$before does not start either. See: journalctl -u lastcopy -n 30" "Non riparte nemmeno la $before. Guarda: journalctl -u lastcopy -n 30"
  fi
  exit 1
}
main "$@"

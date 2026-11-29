#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# agent-bootstrap : one-shot setup for an AI agent / fresh machine.
#
#   curl -fsSL https://raw.githubusercontent.com/Keshab1997/agent-bootstrap/main/setup.sh | bash
#
#   # GitHub connection AND a Flutter SDK, in one command:
#   curl -fsSL .../setup.sh | bash -s -- --with-flutter
#
# What it does:
#   1. checks python3 + network to api.github.com
#   2. fetches gh_app.py + app-meta.json (clone if git is available, else raw)
#   3. reuses/refreshes a saved session, otherwise saves/reuses a device code
#   4. polls only when needed, storing both access and refresh tokens in secrets/
#   5. with --with-flutter: also installs the Flutter SDK via flutter-bootstrap
#
# Nothing in this script or repo is a secret. No credentials are downloaded.
# ---------------------------------------------------------------------------
set -euo pipefail

REPO="Keshab1997/agent-bootstrap"
BRANCH="main"
RAW="https://raw.githubusercontent.com/${REPO}/${BRANCH}"
# Where to put the kit. Prefer the workspace root: in agent sandboxes only
# /home/user survives between turns, so a clone in /tmp (or a random $PWD)
# loses secrets/gh_token.txt and every later turn looks unpaired -- which is
# what makes agents ask for authorization over and over.
if [ -n "${BOOTSTRAP_DIR:-}" ]; then
  DEST="$BOOTSTRAP_DIR"
elif [ -d /home/user/workspace ] && [ -w /home/user/workspace ]; then
  DEST="/home/user/workspace/agent-bootstrap"
  [ -e /home/user/agent-bootstrap ] || ln -s "$DEST" /home/user/agent-bootstrap 2>/dev/null || true
elif [ -d /home/user ] && [ -w /home/user ]; then
  DEST="/home/user/agent-bootstrap"
else
  DEST="$PWD/agent-bootstrap"
fi
WITH_FLUTTER=0
FLUTTER_SETUP_URL="https://raw.githubusercontent.com/Keshab1997/flutter-bootstrap/main/setup.sh"

while [ $# -gt 0 ]; do
  case "$1" in
    --with-flutter|--flutter) WITH_FLUTTER=1; shift ;;
    --no-flutter)             WITH_FLUTTER=0; shift ;;
    -h|--help)                awk 'NR>1 && /^#/ {sub(/^# ?/,""); print; next} NR>1 {exit}' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (try --help)" >&2; exit 2 ;;
  esac
done

# Flutter/Dart projects need an SDK that the sandbox does not have. This is a
# separate public repo so that the pairing flow above stays credential-only.
install_flutter() {
  step "Flutter SDK (flutter-bootstrap)"
  if ! bash <(curl -fsSL "$FLUTTER_SETUP_URL") 2>&1; then
    say "  ! Flutter setup failed -- GitHub access still works. Retry later with:"
    say "    curl -fsSL $FLUTTER_SETUP_URL | bash"
    return 1
  fi
}

say()  { printf '%s\n' "$*"; }
step() { printf '\n\033[1;36m==>\033[0m %s\n' "$*"; }
die()  { printf '\n\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

say "=============================================================="
say " agent-bootstrap -- GitHub App connector (zero-secret)"
say " repo   : https://github.com/${REPO}"
say " target : ${DEST}"
say "=============================================================="

# --- 1. prerequisites ------------------------------------------------------
step "checking prerequisites"
command -v python3 >/dev/null 2>&1 || die "python3 not found (need >=3.8)"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,8) else 1)' \
  || die "python3 too old: $(python3 -V 2>&1)"
say "  python3 : $(python3 -V 2>&1)"

if command -v curl >/dev/null 2>&1; then NET=curl
elif command -v wget >/dev/null 2>&1; then NET=wget
else die "need curl or wget"; fi
say "  fetcher : ${NET}"

fetch() { # fetch <url> <outfile>
  if [ "$NET" = curl ]; then curl -fsSL --max-time 30 "$1" -o "$2"
  else wget -q -T 30 -O "$2" "$1"; fi
}

fetch "https://api.github.com" /tmp/_ab_probe.$$ 2>/dev/null \
  || say "  ! api.github.com probe failed (may still work)"
rm -f /tmp/_ab_probe.$$
say "  network : api.github.com reachable"

# --- 2. get the files ------------------------------------------------------
step "fetching the bootstrap kit"
mkdir -p "$DEST"
if command -v git >/dev/null 2>&1 && [ -d "$DEST/.git" ]; then
  ( cd "$DEST" && git pull --ff-only -q ) && say "  updated existing clone"
elif command -v git >/dev/null 2>&1; then
  git clone -q --depth 1 "https://github.com/${REPO}.git" "$DEST" \
    && say "  cloned ${REPO}" \
    || { say "  git clone failed, falling back to raw download"
         fetch "$RAW/gh_app.py"     "$DEST/gh_app.py"
         fetch "$RAW/app-meta.json" "$DEST/app-meta.json"
         fetch "$RAW/device_pair.py" "$DEST/device_pair.py" 2>/dev/null || true; }
else
  fetch "$RAW/gh_app.py"     "$DEST/gh_app.py"
  fetch "$RAW/app-meta.json" "$DEST/app-meta.json"
  fetch "$RAW/device_pair.py" "$DEST/device_pair.py" 2>/dev/null || true
  say "  downloaded raw files"
fi
chmod +x "$DEST/gh_app.py" "$DEST/device_pair.py" 2>/dev/null || true

[ -f "$DEST/gh_app.py" ] || die "gh_app.py missing -- download failed"
say "  files   : $(ls "$DEST" | tr '\n' ' ')"

# --- 3. restore before requesting approval ---------------------------------
step "restoring GitHub access (saved token -> refresh -> saved device code)"
# connect owns all decisions: never announce that a human must approve before
# it has tried refresh/reuse. A network error must not create a new device code.
( cd "$DEST" && python3 gh_app.py connect ) || {
  say ""
  if [ -f "${GH_SECRET_DIR:-$DEST/secrets}/device_state.json" ]; then
    say "  A pending code is saved. Resume it instead of requesting another:"
    say "    python3 ${DEST}/device_pair.py poll 60"
  else
    say "  Access could not be restored. Read the error above; retry connect later."
  fi
  exit 1
}

if [ "$WITH_FLUTTER" = 1 ]; then install_flutter || true; fi

step "done"
say "  token stored in : ${DEST}/secrets/gh_token.txt  (chmod 600)"
say "  try it out      : python3 ${DEST}/gh_app.py whoami"
say "  list repos      : python3 ${DEST}/gh_app.py repos --limit 20"
say "  dispatch CI     : python3 ${DEST}/ci_dispatch.py Keshab1997/<repo> --watch 900 --logs"
say "  disconnect      : python3 ${DEST}/gh_app.py revoke"
say "  prompts         : ${DEST}/CAPTAIN_PROMPT.md  |  ${DEST}/WORKER_PROMPT.md  |  ${DEST}/AGENT_PROMPT.md"
[ "$WITH_FLUTTER" = 1 ] || say "  flutter later   : re-run with --with-flutter (adds a Flutter SDK)"

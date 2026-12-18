#!/usr/bin/env bash
# Avvio rapido Visto: backend (visto start + Appium) e frontend (pnpm dev).
# Premi "q" per chiudere automaticamente tutti i processi avviati.
set -u

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

BACKEND_PID=""
FRONTEND_PID=""

alive() { [ -n "$1" ] && kill -0 "$1" 2>/dev/null; }

# Termina un processo e tutti i suoi discendenti (pnpm -> vite/node, ecc.).
kill_tree() {
  local pid="$1" child
  for child in $(pgrep -P "$pid" 2>/dev/null); do
    kill_tree "$child"
  done
  kill -TERM "$pid" 2>/dev/null || true
}

cleanup() {
  trap - EXIT INT TERM
  # Only announce a shutdown when a process was actually started.
  local started=0
  if [ -n "$BACKEND_PID" ] || [ -n "$FRONTEND_PID" ]; then
    started=1
    echo
    echo "Chiusura di backend e frontend in corso..."
  fi
  # visto start reagisce a SIGINT come Ctrl+C e arresta anche Appium.
  alive "$BACKEND_PID" && kill -INT "$BACKEND_PID" 2>/dev/null
  kill_tree "$FRONTEND_PID"
  # Attendi fino a 5 s, poi forza il backend e i figli rimasti.
  local i=0
  while [ $i -lt 10 ]; do
    if ! alive "$BACKEND_PID" && ! alive "$FRONTEND_PID"; then
      break
    fi
    sleep 0.5
    i=$((i + 1))
  done
  kill_tree "$BACKEND_PID"
  if [ "$started" -eq 1 ]; then
    echo "Tutti i processi sono terminati."
  fi
}
trap cleanup EXIT INT TERM

# Exit 0 when the Visto toolchain still needs installing/updating, 1 when ready.
# Reuses the backend's own stdlib-only toolchain code through the system python3,
# so no virtualenv is required; falls back to a directory check if python3 fails.
toolchain_needs_setup() {
  local tc_home="$ROOT/.work/home" tc rc
  PYTHONPATH="$ROOT/backend/src" python3 - "$tc_home" 2>/dev/null <<'PY'
import sys
from pathlib import Path
from visto.home import VistoHome
from visto.toolchain import Toolchain, host_key
from visto.commands.setup import pending_names
from visto.toolchain.license import license_accepted

tc = Toolchain(VistoHome(Path(sys.argv[1])))
ready = not pending_names(tc, host_key()) and license_accepted(tc.state())
sys.exit(0 if ready else 10)
PY
  rc=$?
  case "$rc" in
    0) return 1 ;;  # ready
    10) return 0 ;;  # needs setup
  esac
  # Fallback: python3 unavailable or failed; use a simple directory check.
  tc="$tc_home/toolchain"
  if [ -f "$tc/state.json" ] && [ -d "$tc/node" ] && [ -d "$tc/jdk" ] && [ -d "$tc/android-sdk" ] && [ -d "$tc/appium" ]; then
    return 1
  fi
  return 0
}

if ! command -v uv >/dev/null 2>&1; then
  echo "ERRORE: 'uv' non trovato. Guida: https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi
if ! command -v pnpm >/dev/null 2>&1; then
  echo "ERRORE: 'pnpm' non trovato (Node 24 + 'corepack enable')." >&2
  exit 1
fi
NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
if [ "$NODE_MAJOR" -lt 24 ]; then
  echo "ATTENZIONE: il frontend richiede Node 24.x (attuale: $(node -v 2>/dev/null)); passare a Node 24 (es. 'nvm install 24.19')." >&2
fi

# --- Dependencies and toolchain: ask for permission before installing --------
NEED_BACKEND=0
NEED_FRONTEND=0
NEED_TOOLCHAIN=0
[ -d backend/.venv ] || NEED_BACKEND=1
[ -d frontend/node_modules ] || NEED_FRONTEND=1
if toolchain_needs_setup; then
  NEED_TOOLCHAIN=1
fi

if [ "$NEED_BACKEND" -eq 1 ] || [ "$NEED_FRONTEND" -eq 1 ] || [ "$NEED_TOOLCHAIN" -eq 1 ]; then
  echo "The following components are not installed yet:"
  [ "$NEED_BACKEND" -eq 1 ] && echo "  - Backend Python dependencies (uv sync)"
  [ "$NEED_FRONTEND" -eq 1 ] && echo "  - Frontend JavaScript dependencies (pnpm install)"
  [ "$NEED_TOOLCHAIN" -eq 1 ] && echo "  - Visto toolchain (Node, JDK, Android SDK, Appium)"
  echo
  printf 'Install now? [y/N] '
  answer=""
  read -r answer || answer=""
  answer="$(printf '%s' "$answer" | tr '[:upper:]' '[:lower:]' | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
  case "$answer" in
    y | yes) ;;
    *)
      echo "Installation declined: nothing was installed and Visto was not started."
      exit 0
      ;;
  esac
fi

if [ "$NEED_BACKEND" -eq 1 ]; then
  echo "Installing backend Python dependencies (uv sync)..."
  uv sync --project backend --locked --all-groups || exit 1
fi
if [ "$NEED_FRONTEND" -eq 1 ]; then
  echo "Installing frontend JavaScript dependencies (pnpm install)..."
  (cd frontend && pnpm install --frozen-lockfile) || exit 1
fi
if [ "$NEED_TOOLCHAIN" -eq 1 ]; then
  # Runs in the foreground: on the first run the Android SDK license must be
  # accepted interactively, which is impossible for a background process.
  echo "Setting up the Visto toolchain (the Android SDK license is shown on the first run)..."
  if ! uv run --project backend visto setup --home .work/home; then
    echo "ERROR: toolchain setup failed (Android SDK license not accepted or installation error)." >&2
    exit 1
  fi
fi

echo "Avvio backend (API + Appium) su http://127.0.0.1:8000 ..."
uv run --project backend visto start --home .work/home --no-browser &
BACKEND_PID=$!
disown "$BACKEND_PID" 2>/dev/null || true

# Attendi che il backend sia in ascolto prima di avviare il frontend: cosi il
# proxy di Vite non produce errori ECONNREFUSED mentre il backend sta partendo.
echo "Attendo che il backend sia pronto..."
bw=0
while [ $bw -lt 60 ]; do
  if ! alive "$BACKEND_PID"; then
    echo "ATTENZIONE: il backend si e' chiuso durante l'avvio." >&2
    break
  fi
  if curl -sf -o /dev/null http://127.0.0.1:8000/api/health 2>/dev/null; then
    echo "Backend pronto."
    break
  fi
  sleep 1
  bw=$((bw + 1))
done
if [ $bw -ge 60 ] && alive "$BACKEND_PID"; then
  echo "ATTENZIONE: il backend non ha risposto entro 60 s; il frontend potra' mostrare errori temporanei." >&2
fi

echo "Avvio frontend (console di sviluppo) su http://127.0.0.1:5173 ..."
(
  cd "$ROOT/frontend" || exit 1
  exec pnpm dev
) &
FRONTEND_PID=$!
disown "$FRONTEND_PID" 2>/dev/null || true

cat <<EOF

============================================================
  Console (sviluppo):  http://127.0.0.1:5173
  Backend API:         http://127.0.0.1:8000
  Provider AI:         vedi backend/config/llm_offline.json
                       (visto settings use-provider --provider offline)

  Premi "q" per chiudere tutti i processi.
============================================================
EOF

# Attendi "q" (anche senza Invio); esci anche se un processo muore.
while true; do
  key=""
  IFS= read -rsn1 -t 1 key
  status=$?
  key="${key:-}"
  case "$key" in
    q | Q) break ;;
  esac
  # Timeout (tty) o EOF (stdin non interattivo): non saturare la CPU.
  [ "$status" -eq 0 ] || sleep 1
  if ! alive "$BACKEND_PID" || ! alive "$FRONTEND_PID"; then
    echo
    echo "Un processo si è chiuso; arresto tutto."
    break
  fi
done

exit 0

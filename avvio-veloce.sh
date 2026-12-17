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
  echo
  echo "Chiusura di backend e frontend in corso..."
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
  echo "Tutti i processi sono terminati."
}
trap cleanup EXIT INT TERM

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

if [ ! -d backend/.venv ]; then
  echo "Prima installazione: dipendenze backend (uv sync)..."
  uv sync --project backend --locked --all-groups || exit 1
fi
if [ ! -d frontend/node_modules ]; then
  echo "Prima installazione: dipendenze frontend (pnpm install)..."
  (cd frontend && pnpm install --frozen-lockfile) || exit 1
fi

# Il toolchain (Node, JDK, Android SDK, Appium) si prepara in primo piano: alla
# prima esecuzione la licenza Android SDK va accettata interattivamente, cosa
# impossibile per un processo avviato in background.
echo "Preparazione toolchain Visto (alla prima esecuzione viene mostrata la licenza Android SDK)..."
if ! uv run --project backend visto setup --home .work/home; then
  echo "ERRORE: toolchain non installato (licenza Android SDK non accettata oppure errore di installazione)." >&2
  exit 1
fi

echo "Avvio backend (API + Appium) su http://127.0.0.1:8000 ..."
uv run --project backend visto start --home .work/home --no-browser &
BACKEND_PID=$!
disown "$BACKEND_PID" 2>/dev/null || true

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

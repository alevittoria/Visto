# Avvio veloce

Lo script richiede Node 24.x, `uv` e `pnpm`.

Con lo script (avvia backend + frontend e si chiude con il tasto "q"):

```bash
./avvio-veloce.sh
```

Alla prima esecuzione lo script prepara il toolchain in primo piano (`visto setup`):
vien mostrata la licenza Android SDK e va accettata scrivendo `y`. Le esecuzioni
successive la rilevano già accettata e proseguono senza prompt.

## Avviare il progetto

```bash
visto start        # installs the toolchain on first run, then serves the web console
visto doctor       # diagnostics if something is not ready
```

From source (development):

```bash
cd backend && uv sync && uv run visto start   # backend + console
cd frontend && pnpm install && pnpm dev       # console dev server (Vite)
```

## Usare il modello LLM offline (già configurato)

Il ramo `llm-offline` include già un provider `offline` che punta al server locale
definito in `backend/config/llm_offline.json`.

```bash
visto settings use-provider --provider offline
```

Poi scegli il dispositivo e avvia la run dalla console (o `visto start`).
Nessuna API key da inserire: viene letta dal file JSON.

## Configurare un nuovo modello LLM offline

Modifica `backend/config/llm_offline.json`:

```json
{
  "base_url": "http://127.0.0.1:8080/v1",
  "api_key": "dummy-key",
  "model": "nome-del-modello"
}
```

- `base_url`: URL OpenAI-compatibile del server locale (Ollama, vLLM, llama.cpp...),
  senza credenziali né query string.
- `api_key`: chiave del server; per server che non la verificano va bene una dummy.
- `model`: id del modello (deve essere un vision model: gli screenshot vengono inviati).

Poi riavvia `visto start`.

Nota: `visto settings verify-key` verifica la chiave salvata nei settings, non
quella del JSON; per provare il server direttamente:
`curl http://127.0.0.1:8080/v1/models` (adatta host e porta al tuo `base_url`).

Note:

- Percorso del file sovrascrivibile con `VISTO_LLM_OFFLINE_CONFIG=/per/ass/llm.json`.
- Nessun fallback automatico: se il server non risponde la run fallisce come
  errore infrastrutturale.
- Il file JSON contiene una chiave locale: non committarlo su remote pubblici.

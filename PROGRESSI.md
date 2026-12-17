# PROGRESSI — ramo `llm-offline`

Obiettivo: usare un LLM offline/locale al posto del provider cloud, configurabile
facilmente tramite un file JSON. Analisi di riferimento: `set_llm_offline.md`.

## Stato

- [x] File JSON di configurazione `backend/config/llm_offline.json` con le coordinate
      del modello offline (base URL, chiave, modello) — preso da
      `~/.pi/agent/models.json`, provider `basalt_rtx40_ASUS_Vittoria`.
- [x] Modulo `backend/src/visto/adapters/ai/offline_config.py`: lettura e validazione
      del JSON (variabile d'ambiente `VISTO_LLM_OFFLINE_CONFIG` per sovrascrivere il
      percorso; default: `backend/config/llm_offline.json`).
- [x] Adapter `OfflineAgent` (`adapters/ai/offline.py`): wire format OpenAI-compatible
      chat completions (testo + immagini + JSON mode); registrato in `AGENTS` e in
      `PROVIDERS` (selezionabile da CLI/console come provider `offline`).
- [x] `http_worker.py`: endpoint del provider offline risolto dal file di
      configurazione locale (mai dal packet del chiamante); redirect sempre rifiutati.
- [x] Bypass del gate "chiave obbligatoria" per il provider offline (chiave dal JSON):
      CLI e readiness API accettano la chiave del file senza `set-key`.
- [x] Test dedicati `backend/tests/test_ai_offline.py` (16 test, solo fake, nessuna
      rete): caricamento/validazione config, wire format, chiavi, errori, endpoint
      del worker. Suite completa: 747 passed (2 fallimenti in `test_commands_doctor`
      esistenti anche su albero pulito).
- [x] References documentali (`docs/references.md`, sezione "Offline provider").
- [x] Istruzioni sintetiche `avvio_veloce.md` (avvio progetto + configurazione nuovo
      modello offline via JSON).
- [x] Script `avvio-veloce.sh`: avvia backend (`visto start`, home `.work/home`) e
      frontend (`pnpm dev`), attende "q" (o la morte di un processo) e chiude tutti
      i processi; logica verificata con stub (nessun servizio reale avviato).

## Prossimi passi

- [ ] Verifica live contro il server locale (richiede il server acceso; prerequisito
      dichiarato, non eseguita automaticamente).

## Note

- Il file `backend/config/llm_offline.json` contiene indirizzi di rete locali e una
  chiave del server LLM locale: non pushare questo ramo su remote pubblici e valutare
  se tenerlo fuori dal controllo versione in futuro.
- Nessun fallback automatico: se il server offline non risponde, la run fallisce in
  modo infrastrutturale (policy del progetto).

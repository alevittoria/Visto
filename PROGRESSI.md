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

## Prossimi passi

- [ ] Adapter `OfflineAgent` + registrazione in `AGENTS`/`PROVIDERS`.
- [ ] Supporto endpoint offline nel worker HTTP sandbox.
- [ ] Bypass del gate "chiave obbligatoria" per il provider offline (chiave dal JSON).
- [ ] Test + verifica.

## Note

- Il file `backend/config/llm_offline.json` contiene indirizzi di rete locali e una
  chiave del server LLM locale: non pushare questo ramo su remote pubblici e valutare
  se tenerlo fuori dal controllo versione in futuro.
- Nessun fallback automatico: se il server offline non risponde, la run fallisce in
  modo infrastrutturale (policy del progetto).

# PROGRESSI — ottimizzazione per modelli LLM piccoli

Piano di riferimento: `zdocs_analisi/analisi_workflow_attuale.md` (P1–P8).
Ramо: `llm-offline`. Un commit per intervento; test backend eseguiti a ogni commit.

## Fatto

### 2. Etichette corte O1/A1 + wording coordinate (P2+P7) — commit 4262e09
- Le immagini presentate portano etichette `O1..On` nella riga-descrizione; l'azione
  precedente è `A1`. `decode_decision` rimappa le etichette agli ID reali (gli ID veri
  restano accettati); la validazione di dominio resta severa sugli ID reali.
- Nuovo core prompt `agent-core-v3.md` + versioni `android-agent-v5`/`ios-agent-v3`;
  le coordinate sono dichiarate nelle dimensioni dell'immagine presentata (prima il
  testo diceva "original width and height": mismatch silenzioso quando l'immagine
  viene ridimensionata).

### 3. Metadata compatto (P3) — commit corrente
- Il blob JSON per turno perde: dump integrali dei dataclass (`recent_decisions` con
  run_id/decision_id/identity/usage/piani duplicati fino a 9 volte), `configuration`
  completa. Al loro posto: `limits` compatto (numeri + capacità), piano una sola volta,
  `steps` come log proiettato (passo, comando sintetizzato con coordinate nella scala
  dell'immagine presentata, esito tecnico), `previous_action`/`previous_receipt` in
  3 campi con etichette, risposte utente senza ID interni. Dimensioni tipiche: 1–2 KB.
- Scelta: JSON compatto invece di prosa (l'analisi preferiva la prosa): stesso taglio
  dei token, formato stabile per i fake wire dei test e per i consumer CLI.
- Test: nuovi test su compattezza/plan-unico e su rimappatura etichette; assert
  aggiornati in test_cli/test_ai_imaging.

### 1. Turno di riparazione su errori di formato (P1) — commit 2576e9e
- `adapters/ai/agent.py`: `decide()` ora ripete la richiesta (max `MAX_FORMAT_REPAIRS = 2`)
  quando il problema è solo di formato dell'output (`json.loads`, `check_schema`,
  `validate_decision` → `ValueError`). Nessun comando viene eseguito prima della
  decisione valida, quindi il retry non viola il divieto di retry cieco delle mutazioni.
- `_append_correction()` aggiunge un turno assistant/user di correzione ai formati
  wire multi-turn (`messages` di Anthropic/offline, `input` role-based di OpenAI);
  Gemini (input flat) resta terminale come prima.
- Refusal, risposte incomplete, timeout e errori di trasporto restano terminali
  (invariati): la riparazione riguarda solo errori di formato riparatibili.
- `AgentReply.requests_made` (default 1) porta in `RunLoop` il conteggio dei turni
  di riparazione nel budget inferenze (`application/loop.py`, `application/context.py`).
- Test: `tests/test_ai.py` — caso "not JSON" spostato da never-retry a due nuovi test
  (riparazione bounded + limite tentativi).

## Prossimi passi (dall'analisi)
- P5: schema appiattito + degradazione json_object per provider offline deboli.
- P4: scomposizione del core prompt in sezioni condizionali (attachments/answers).
- P8/P6: profilo "small model", riuso osservazione se frame invariato, settle adattivo.

## Stato verifica
- `backend`: 753 test passati (suite completa).
- Nessuna modifica a dominio/application semantici: evidenza pre/post, comandi
  tipizzati, budget, lease e cancellazione invariati.
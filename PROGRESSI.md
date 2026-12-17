# PROGRESSI — ottimizzazione per modelli LLM piccoli

Piano di riferimento: `zdocs_analisi/analisi_workflow_attuale.md` (P1–P8).
Ramо: `llm-offline`. Un commit per intervento; suite backend (755 test) verde a ogni commit.

Stato: implementati P1, P2, P3, P4 (ridotta), P5 (ridotta), P7. Rimandati con motivazione:
P5.1 (schema appiattito), P6 (settle adattivo/riuso frame), P8 (profilo small model) —
tutti e tre chiedono taratura su modelli reali prima di essere introdotti.
Dettaglio dei rimandi, bozze di intervento e ordine di ripresa:
`zdocs_analisi/interventi_rimandati.md`.

Commit (in ordine): 
1. `2576e9e` — P1 turno di riparazione
2. `4262e09` — P2 etichette O1/A1 + P7 wording coordinate
3. `e3066d5` — P3 metadata compatto
4. `dbe59fc` — P5 ridotta json_object offline
5. `854cb6b` — P4 ridotta sezione attachments condizionale
6. corrente — chiusura e stato finale

## Fatto

### 2. Etichette corte O1/A1 + wording coordinate (P2+P7) — commit 4262e09
- Le immagini presentate portano etichette `O1..On` nella riga-descrizione; l'azione
  precedente è `A1`. `decode_decision` rimappa le etichette agli ID reali (gli ID veri
  restano accettati); la validazione di dominio resta severa sugli ID reali.
- Nuovo core prompt `agent-core-v3.md` + versioni `android-agent-v5`/`ios-agent-v3`;
  le coordinate sono dichiarate nelle dimensioni dell'immagine presentata (prima il
  testo diceva "original width and height": mismatch silenzioso quando l'immagine
  viene ridimensionata).

### 5. Sezioni condizionali nel prompt (P4, versione ridotta) — commit corrente
- Nuovo core `agent-core-v4.md`: il paragrafo su allegati/confronto layout/findings
  (~1,3 KB) vive in `agent-attachments.md` e viene iniettato **solo** nei turni con
  attachment (nel goal o presentati); versioni `android-agent-v6`/`ios-agent-v4`.
- Le istruzioni si compongono per turno (`render_instructions(..., attachments=...)`)
  con cache dei file prompt; `build_request` riceve le istruzioni del turno.
- Il core resta invariato nel resto: una riscrittura minima completa (~15 righe) è
  rimandata per non toccare la semantica delle regole senza prove su modelli reali.

### 4. Degradazione json_object per provider offline (P5, versione ridotta) — commit dbe59fc
- `offline_config`: nuova opzione `structured_output` (default true). Con `false`,
  `OfflineAgent` invia `response_format: {"type": "json_object"}` e include lo schema
  di decisione come testo nel system prompt: i server locali che non servono
  json_schema restano utilizzabili; la decode/validazione client resta identica e severa.
- Scelta: l'appiattimento completo dello schema anyOf a 5 rami (P5.1) è rimandato:
  tocca tutti e 4 i provider, la validazione locale e gran parte dei test wire; i
  turni di riparazione (P1) e le etichette (P2) coprono già la maggior parte dei
  fallimenti di formato dei modelli piccoli. Da valutare con prove su modello reale.

### 3. Metadata compatto (P3) — commit e3066d5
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
- P5.1: schema appiattito (valutare con prove su modello piccolo reale).
- P8: profilo "small model" (schema/limiti immagine/max_output_tokens per classe di
  modello): serve taratura su modelli reali, structure pronta (versioning prompt +
  image_limits per provider + max_output_tokens per agente).
- P6: riuso osservazione se frame invariato (hash sha256 disponibile), settle
  adattivo per tipo di comando: impatto basso, policy da tarare.
- Valutare una run etichettata end-to-end con un modello piccolo locale per
  misurare il guadagno di P1–P4 (prerequisiti in docs/evaluation).

## Segnalazioni
- `backend/config/llm_offline.json` è tracciato da git e contiene una API key: da
  valutare rimozione dal tracking e rotazione della chiave (non toccato in questo
  ramo per non interrompere l'ambiente locale).

## Stato verifica
- `backend`: 753 test passati (suite completa).
- Nessuna modifica a dominio/application semantici: evidenza pre/post, comandi
  tipizzati, budget, lease e cancellazione invariati.
# PROGRESSI — ottimizzazione per modelli LLM piccoli

Piano di riferimento: `zdocs_analisi/analisi_workflow_attuale.md` (P1–P8).
Ramо: `llm-offline`. Un commit per intervento; test backend eseguiti a ogni commit.

## Fatto

### 1. Turno di riparazione su errori di formato (P1) — commit corrente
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
- P2: etichette corte O1/A1 al posto degli UUID presentati al modello.
- P3: metadata compatto (piano singolo + log proiettato invece di dump JSON).
- P5: schema appiattito + degradazione json_object per provider offline deboli.
- P4/P7/P8: prompt a sezioni, wording coordinate, profilo "small model".

## Stato verifica
- `backend`: 704 test passati (suite completa, esclusi test API lenti non toccati).
- Nessuna modifica a dominio/application semantici: evidenza pre/post, comandi
  tipizzati, budget, lease e cancellazione invariati.
# Interventi rimandati — analisi workflow per modelli LLM piccoli

Riferimento: `analisi_workflow_attuale.md` (P1–P8). Questo elenco descrive in dettaglio
ciò che **non** è stato implementato nella serie di commit su `llm-offline` (P1, P2, P3,
P4 ridotta, P5 ridotta, P7 implementate; vedi `../PROGRESSI.md`), con motivazione,
bozza di intervento e prerequisiti per riprendere il lavoro.

Nessun rimando riguarda garanzie di prodotto: evidenza pre/post azione, comandi
tipizzati, divieto di retry cieco delle mutazioni, validazione locale severa,
budget/lease/cancellazione e separazione esito tecnico/semantico sono intatti.

---

## 1. P5.1 — Appiattimento dello schema di decisione (rimandato: rischio/alto, effort medio-alto)

### Cosa esiste oggi
`backend/src/visto/adapters/ai/schema.py`:
- `SCHEMA`: oggetto unico con `next` definito come `anyOf` a **5 varianti**
  (`act` / `observe_after` / `ask_user` / `view_attachments` / `conclude`), ognuna con
  i propri campi obbligatori e `additionalProperties: false`.
- `COMMAND`: `anyOf` a **7 varianti** (tap, long_press, swipe, type_text, back, home,
  enter), annidata dentro la variante `act`.
- `previous_effect`: `anyOf` di `null` o oggetto.

### Il problema (dall'analisi)
Il supporto reale all'`anyOf` profondo è eterogeneo: Anthropic già rimuove keyword non
supportate (`without_keywords`), i server offline che servono solo `json_object` non
ricevono alcuno schema, e i modelli piccoli locali raramente rispettano `anyOf` profondi
con required per ramo. È una causa plausibile di output malformed nei run locali.

### Perché è stato rimandato
1. **Superficie di modifica ampia**: l'appiattimento tocca tutti e 4 i provider wire
   (`openai.py`, `anthropic.py`, `gemini.py`, `offline.py`), la riscrittura di
   `check_schema` e `decode_decision`, e gran parte dei test wire
   (`test_ai.py`, `test_ai_offline.py`, `test_ai_providers.py` — comprese le assert su
   keyword dello schema e sul limite di union Anthropic — e i fake wire di
   `test_cli.py` che producono payload nidificati).
2. **Collizioni di nomi**: `verdict`, `explanation`, `observation_ids` esistono sia in
   `previous_effect` sia in `conclude`; appiattire senza namespacing produce un campo
   ambiguo. Con il namespacing (`effect_verdict`, `conclude_verdict`, …) lo schema
   wire diventa più grande e meno leggibile: il beneficio per i modelli piccoli è
   incerto e andrebbe misurato, non dato per scontato.
3. **Mitigazioni già attive**: i turni di riparazione (P1) recuperano già gran parte
   degli errori di schema, le etichette (P2) eliminano la copia degli UUID e la
   degradazione `json_object` (P5 ridotta) copre i server locali più semplici. Il
   salto residuo atteso è minore di quanto l'analisi suggerisse al momento
   dell'ordinamento dei lavori.

### Bozza di intervento (se si decide di procedere)
1. Schema flat: un unico oggetto con discriminante `kind` enumerato e tutti i campi
   opzionali (`null` se non usati), namespaced per ramo; niente `anyOf` lato wire.
2. `check_schema` continua a essere l'autorità locale: tabella di regole per `kind`
   (campi obbligatori per ramo, bounds, enum) — la severità non cambia, cambia solo
   ciò che il provider vede.
3. `decode_decision` legge i campi flat e costruisce gli stessi dataclass di oggi.
4. Migrare i test wire e i fake CLI al formato flat; aggiornare le assert sulle
   keyword (il test sul limite di union Anthropic diventa banale: 0 union).
5. **Prerequisito consigliato**: una valutazione etichettata end-to-end
   (`docs/evaluation/`) con un modello piccolo reale, schema flat vs schema attuale,
   per dimostrare il guadagno prima dell'introduzione.

---

## 2. P4 — Residui della scomposizione del prompt (parzialmente fatto)

### Cosa è stato fatto
La sezione allegati/confronto layout (~1,3 KB) è estratta in `agent-attachments.md` e
iniettata solo nei turni con attachment (core `agent-core-v4.md`, versioni
`android-agent-v6`/`ios-agent-v4`); le istruzioni si compongono per turno con cache
(`render_instructions(..., attachments=...)`).

### Cosa è stato rimandato
1. **Core minimo "sempre attivo" (~15 righe)**: l'analisi propone di ridurre il core
   a ruolo, fedeltà all'obiettivo, una decisione sola, evidenza pre/post, mai
   concludere da un receipt tecnico. Rimandato perché è una riscrittura editoriale
   delle regole *sempre* attive: senza una valutazione comparativa su modelli reali il
   rischio è di indebolire regole semantiche (fedeltà all'obiettivo, divieto di
   verdetti da receipt tecnici) per risparmiare token. Le regole oggi sono dense ma
   testate; la riduzione va provata, non assumibile.
2. **Sezione `answers` condizionale**: la frase "User answers are attributed
   clarifications" è rimasta nel core. È una sola riga (costo trascurabile) e la sua
  -conditionale richiederebbe un secondo segnaposto e un parametro in più per un
   guadagno di pochi token: non lo giustifica.

### Bozza di intervento
- Nuovo core versionato con segnaposti `{{ANSWERS_SECTION}}` (e, se si procede,
  blocco core ridotto); `render_instructions(version, platform, attachments=..., answers=...)`;
  bump di versione e pin nei test; valutazione A/B su modello piccolo prima/dopo.

---

## 3. P6 — Inefficienze del workflow (rimandate: impatto basso, policy da tarare)

### 3.1 Riuso dell'ultima osservazione se il frame è invariato
Oggi si cattura uno screenshot a ogni turno anche dopo `view_attachments` o
`ask_user`, quando nulla è cambiato sull'oggetto testato. L'hash sha256 è già
disponibile (`Observation.screenshot.sha256`): si potrebbe riusare l'ultima
osservazione evitando riga-descrizione e immagine duplicati nel contesto.

**Perché rimandato**: la regola di prodotto "osservazione fresca prima di giudicare
un effetto" è vincolante (`validate_decision` verifica `captured_at` rispetto al
receipt precedente). Il riuso è lecito solo nei turni **senza mutazione** e va
progettato con cura per non intaccare quella garanzia; l'impatto sui token è medio-basso
riguardo il salto già ottenuto con P3. File interessati: `application/loop.py`
(`_capture`, `_context`), `application/context.py`.

### 3.2 Settle adattivo per tipo di comando
Oggi: `DEFAULT_SETTLE_MS = 1500` fisso dopo ogni comando. Per `back`/`home`/
`observe_after` è spesso eccessivo.

**Perché rimandato**: l'analisi stessa la qualifica "policy da tarare, non
criticità". Una policy per tipo di comando va calibrata su device/emulatori reali
(misurando i tempi di animazione) e incide sul budget wall-clock: senza misure è
un indovinello. File interessato: `application/loop.py` (`_drive`, `_execute`).

### 3.3 Rilettura della history a ogni turno (O(n²))
`_context` rilegge l'intera history dallo store a ogni turno. Accettabile alla scala
attuale; da ottimizzare (history incrementale in sessione o query mirate allo store)
solo se i run si allungheranno molto. L'analisi lo indica esplicitamente come
    accettabile alla scala attuale.

### 3.4 Poll da 50 ms in `_decide`
Rimandato perché l'analisi lo dichiara irrilevante: `asyncio.wait` con timeout 0.05 s
su un singolo task; qualsiasi modifica qui è puro rischio.

---

## 4. P8 — Profilo di modello ("small" vs "frontier") (rimandato: serve taratura)

### L'idea dell'analisi
Un profilo selezionato dall'allowlist/identità modello che sceglie: schema ridotto,
etichette brevi (oggi già globali), prompt core minimale, limiti immagine, turno di
riparazione più lungo, `max_output_tokens` più basso ed eventuale `temperature`
controllata per ridurre la deriva.

### Perché è stato rimandato
1. **Servono misure reali**: definire soglie/allowlist ("quali modelli sono small?")
   senza run etichettati su modelli piccoli locali significa indovinare. Un profilo
   sbagliato penalizza i modelli frontiera (es. schema/limiti troppo stretti).
2. **La struttura portante già esiste**, quindi l'intervento futuro è a basso rischio:
   - versioning dei prompt (`INSTRUCTION_VERSIONS`/`INSTRUCTION_CORES`) mostra che il
     progetto sa gestire varianti versionate;
   - `image_limits()` è già per-classe di modello (`AnthropicAgent` con
     `STANDARD_RESOLUTION` è il precedente);
   - `max_output_tokens` è già parametro per agente;
   - i turni di riparazione (P1) sono già un unico puntino da rendere per-profilo
     (`MAX_FORMAT_REPAIRS` in `adapters/ai/agent.py`).

### Bozza di intervento
1. `ModelProfile` (dataclass) in `adapters/ai`: campi per varianti prompt, limiti
   immagine, numero riparazioni, `max_output_tokens`, eventuale schema flat (se P5.1
   viene accettato).
2. Selezione per pattern di identità modello (allowlist esplicita in config, non
   euristiche implicite); wire in `VisionAgent.__init__`/`decide`.
3. Test: profili deterministici per modello noto; nessun cambio di comportamento per
   i provider attuali finché il profilo non viene attivato.

---

## 5. P1.2 — Decodifica "indulgente" sui dettagli non semantici (parzialmente fatto)

### Cosa è stato fatto
Le etichette brevi `O1/A1` al posto della copia degli UUID (P2) eliminano la fonte
d'errore più comune.

### Cosa è stato rimandato
L'accettazione di "numeri come stringhe, enum in maiuscolo/minuscolo, interi come
float" lato parsing. **Motivazione**: la validazione locale severa è l'ultima linea
di difesa e i turni di riparazione (P1) già recuperano questi errori rimandando al
modello il difetto specifico; allargare l'accettazione senza evidenze ridurrebbe la
strictness del parsing senza un beneficio misurato. Se una valutazione etichettata
mostrasse che certi modelli sbagliano ricorrentemente solo la capitalizzazione degli
enum, la indulgenza andrebbe introdotta per quel caso specifico, mantenendo severi
bounds e citazioni reali.

---

## Ordine di ripresa consigliato

1. **Valutazione end-to-end etichettata** con un modello piccolo locale (prerequisito
   per P5.1, P4-core-ridotto, P8): senza questa misura, i rimandi sopra restano
   scelte motivate ma non validate.
2. P8 (profilo) prima di P5.1: il profilo è a basso rischio e permetterà poi schema
   ridotto, prompt ridotto e limiti immagine selettivi con lo stesso meccanismo.
3. P6.1/P6.2 solo se la valutazione mostra che turni/catture ridondanti pesano
   davvero sul costo o sull'affidabilità.
# Changelog

Tutte le modifiche rilevanti del progetto sono documentate in questo file.

Il formato segue, per quanto applicabile, i principi di Keep a Changelog. La
versione corrente del pacchetto resta `0.1.0`; la sezione seguente descrive il
lavoro presente nel working tree dopo il commit `f3c9a9e` (`Add CadQuery export
tool`) e non ancora incluso in una release.

## [Unreleased] - 2026-07-21

### Riepilogo

- Ripensata la verifica CAD come pipeline a livelli: normalizzazione del prompt,
  validazione statica, esecuzione isolata, analisi geometrica deterministica,
  eventuale verifica visiva selettiva e aggregazione finale.
- Eliminato il comportamento permissivo che poteva restituire `PASS` senza una
  prova sufficiente. Un requisito rigido non verificabile produce ora
  `INCONCLUSIVE`, mentre gli errori di input o di esecuzione producono `ERROR`.
- Introdotti risultati strutturati e versionati, con esito ed evidenze per ogni
  criterio, proprietà geometriche, artifact generati, tempi per fase, diagnostica
  della cache e suggerimenti di correzione.
- Spostata l'esecuzione CadQuery in un processo figlio con timeout, directory
  temporanea e cache content-addressed, riducendo l'impatto dei crash nativi di
  OpenCascade, in particolare su Windows.
- Resa la visione OpenAI un fallback mirato ai soli criteri visivi irrisolti,
  anziché un passaggio obbligatorio della verifica.
- Sostituito il vecchio harness di valutazione non riproducibile con una suite
  offline di 33 casi, comprensiva di positivi, negativi, ambigui, contraddittori,
  invalidi e coppie quasi equivalenti.
- Reso il modello locale Torch/Transformers opzionale e lazy-loaded, riducendo in
  modo sostanziale il tempo di import del server.

### Contratto di verifica e risultati strutturati

- Aggiunti i modelli Pydantic condivisi in `src/models.py`:
  `VerificationStatus`, `CriterionStatus`, `CriterionSpec`, `NormalizedPrompt`,
  `CriterionResult`, `GeometryProperties`, `PhaseTimings`, `GeometryExecution`,
  `VerificationResult` e `GenerationResult`.
- Estesi gli esiti complessivi a `PASS`, `FAIL`, `INCONCLUSIVE` ed `ERROR`.
- Aggiunta la versione dello schema di risposta (`schema_version: 1.0`).
- Aggiunto un risultato separato per ciascun criterio, comprendente:
  valore atteso e rilevato, tolleranza, sensibilità all'orientamento, metodo di
  verifica, evidenza testuale e confidenza.
- Aggiunti `adherence_score`, elenchi dei criteri verificati, falliti o
  inconcludenti, errori di compilazione, suggerimenti correttivi e diagnostica.
- Mantenuti al livello principale i campi legacy essenziali (`status`,
  `reasoning`, `criteria`) per agevolare i client esistenti.
- Configurati i tool FastMCP con output strutturato e schemi Pydantic concreti.
- Definita una regola di aggregazione conservativa:
  un criterio rigido fallito forza `FAIL`; un criterio rigido irrisolto forza
  `INCONCLUSIVE`; soltanto criteri rigidi tutti dimostrati consentono `PASS`.
- Aggiunto un controllo di validità di sistema: una shape dichiarata non valida
  da OpenCascade viene registrata come fallimento rigido aggiuntivo.

### Normalizzazione dei criteri

- Aggiunto `src/prompt_normalizer.py` per estrarre esclusivamente informazioni
  esplicite dal testo, senza inventare dimensioni o unità mancanti.
- Supportate terne dimensionali nelle forme `X x Y x Z`, `X by Y by Z` e relative
  varianti, con conversione canonica in millimetri.
- Supportate unità in millimetri, centimetri e pollici.
- Supportate tolleranze esplicite, convertite anch'esse in millimetri.
- Le dimensioni senza unità vengono ora segnalate come ambigue e non sono
  utilizzate per dichiarare una verifica positiva.
- Aggiunto il confronto del bounding box indipendente dall'orientamento per
  impostazione predefinita; la corrispondenza degli assi diventa obbligatoria
  quando il prompt contiene indicazioni di asse o orientamento.
- Estratti criteri deterministici per numero di solidi e validità della shape.
- Riconosciuti criteri visivi o non ancora coperti da detector dedicati, tra cui
  fori passanti o ciechi, cavità, maniglie, profili ovali/ellittici, fillet,
  chamfer, simmetrie, pattern, staffe e snap-fit.
- Aggiunta la rilevazione preliminare di richieste contraddittorie, come una shape
  richiesta simultaneamente piena e cava.

### Validazione statica e sicurezza operativa

- Aggiunto `src/static_validation.py` per analizzare l'AST prima di avviare
  CadQuery.
- Gli script con errori sintattici o di lettura vengono rifiutati prima
  dell'esecuzione.
- Limitati gli import ammessi a `cadquery` e `math`.
- Bloccati moduli pericolosi o estranei al modello CAD, inclusi `os`, `pathlib`,
  `subprocess`, `socket`, `requests`, `urllib`, `ctypes`, `asyncio` e `shutil`.
- Bloccate chiamate dinamiche o di I/O come `eval`, `exec`, `compile`, `open` e
  `__import__`.
- Richiesto che lo script assegni il modello a `result` oppure chiami
  `show_object(...)`; l'assenza di entrambi è ora un errore esplicito.
- Conservato un avviso diagnostico quando lo script usa soltanto `show_object`
  senza assegnare la variabile convenzionale `result`.
- Documentato che la policy AST, il processo figlio e il timeout riducono il
  rischio operativo, ma non costituiscono ancora una sandbox di sicurezza a
  livello di sistema operativo.

### Esecuzione isolata e analisi geometrica

- Aggiunto `src/geometry_executor.py` come orchestratore dell'esecuzione CadQuery.
- Aggiunto `src/geometry_worker.py` come entry point del processo figlio.
- Ogni script viene copiato in una directory temporanea e avviato con un timeout
  configurabile; stdout, stderr, codice di uscita ed errori restano separati dal
  canale stdout usato dal protocollo MCP.
- Su Windows il worker disabilita i dialoghi nativi di errore e termina con
  `os._exit(0)` dopo avere scritto risultato e artifact, evitando che un crash di
  OpenCascade durante lo shutdown blocchi il server.
- Estratte deterministicamente le seguenti proprietà:
  bounding box, volume, area, centro di massa, numero di solidi, shell, facce,
  spigoli e vertici, validità della shape e presenza di corpi disconnessi.
- Le shape multi-body vengono aggregate in un compound ai fini dell'analisi.
- Il worker genera STEP come artifact primario; l'STL viene prodotto soltanto
  quando serve per il rendering o per un export richiesto.
- Aggiunti errori espliciti per assenza di solidi, timeout, uscita anomala del
  worker e payload strutturato non valido.
- Aggiornato `src/render_cad.py` per predisporre una cache locale portabile e per
  accettare sia `result` sia l'ultimo oggetto passato a `show_object`.

### Verifica geometrica deterministica

- Il bounding box viene confrontato direttamente con i valori attesi in
  millimetri.
- In assenza di una tolleranza esplicita viene applicata una tolleranza
  conservativa pari al massimo tra `0,1 mm` e lo `0,5%` della dimensione maggiore.
- Il numero di solidi viene verificato tramite la topologia OpenCascade.
- La validità geometrica viene verificata tramite `isValid()`.
- I criteri per i quali non esiste un detector deterministico restano
  `INCONCLUSIVE`, salvo successiva evidenza visiva.
- Per gli errori dimensionali viene prodotto un suggerimento correttivo minimo,
  limitato alle dimensioni complessive rilevate e attese.

### Cache e prestazioni

- Aggiunta una cache content-addressed della geometria basata su:
  contenuto dello script, versione CadQuery, versione Python e versione dello
  schema della cache.
- Il risultato geometrico e lo STEP vengono riutilizzati soltanto se tutti gli
  artifact dichiarati sono ancora presenti.
- Aggiunto `src/cache_keys.py` per separare le invalidazioni dei diversi livelli:
  geometria, criteri normalizzati, configurazione di rendering e modello visivo.
- La modifica di una tolleranza o del prompt non forza quindi la ricompilazione
  della stessa geometria.
- Registrati tempi separati per validazione statica, normalizzazione, compilazione,
  export, analisi geometrica, rendering, API e totale.
- Aggiunto il flag `cache_used` sia all'esecuzione interna sia alla risposta MCP.

### Rendering Blender e visione selettiva

- Riscritto `src/generate_png_views.py` come renderer configurabile e limitato alle
  viste effettivamente richieste.
- Impostate come default quattro viste informative: isometrica, frontale, destra
  e superiore.
- Aggiunte anche le definizioni opzionali `back_left` e `bottom_right`.
- Impostati rendering quadrato a 512 px, camera ortografica e motore Eevee Next
  come default, con fallback a Eevee per versioni Blender meno recenti.
- Aggiunti controlli su viste sconosciute, dimensione immagine non valida, timeout,
  codice di uscita Blender e PNG mancanti.
- Eliminato lo script Blender temporaneo al termine del rendering, anche in caso
  di errore.
- Il percorso visivo viene attivato soltanto quando esistono criteri irrisolti,
  la modalità configurata lo consente, è presente `OPENAI_API_KEY` e Blender è
  disponibile.
- Aggiunte le modalità `auto`, `off` e `always` tramite
  `CADQUERY_MCP_VISION_MODE`.
- Tutti i criteri visivi irrisolti vengono inviati in una singola chiamata API e
  tutte le immagini esistenti vengono inviate con dettaglio `low`.
- Il prompt visivo vieta esplicitamente di dichiarare misure, tolleranze,
  profondità o giochi dedotti dalle immagini.
- La risposta visiva restituisce un assessment separato per ID e usa
  `INCONCLUSIVE` quando le viste non costituiscono una prova sufficiente.
- Registrate metriche di utilizzo: numero e byte delle immagini, token in input e
  output, chiamate API e costo stimato.
- Il costo resta pari a zero finché non vengono configurate esplicitamente le
  tariffe per milione di token, evitando l'uso silenzioso di prezzi obsoleti.
- Eventuali problemi di Blender o OpenAI vengono conservati nella diagnostica
  senza promuovere automaticamente i criteri irrisolti a `PASS`.

### Export CAD

- Consolidato `export_cad_query` come tool MCP con output strutturato.
- Supportati formati STEP/STP e STL, con normalizzazione di `stp` a `step` e
  rimozione dei duplicati.
- L'export gira in un processo figlio e adotta le stesse precauzioni Windows per
  i crash nativi in fase di shutdown.
- Aggiunti directory di output predefinita, timeout configurabile, bounding box
  restituito al chiamante e percorsi assoluti degli artifact.
- Quando viene richiesto un preview, STL viene incluso automaticamente anche se
  non era tra i formati espliciti.
- Aggiunta la generazione opzionale delle viste PNG nella sottodirectory
  `preview`.
- Distinto il caso di export riuscito ma preview fallito: gli artifact CAD già
  creati vengono comunque restituiti nella risposta di errore.
- Centralizzata in `Settings` la configurazione condivisa di timeout, Blender e
  rendering.

### Server, packaging e portabilità

- Aggiunto un vero entry point console `cadquery-mcp-server = server:main`.
- Corretto il packaging Setuptools per includere il modulo `server` e i package
  `src`.
- Spostati `torch` e `transformers` nell'extra opzionale `generation`; il server
  di verifica core non li installa né li importa all'avvio.
- Il modello `ricemonster/codegpt-small-sft` viene caricato soltanto alla prima
  chiamata a `generate_cad_query`.
- Migliorato il messaggio di errore quando l'extra di generazione non è installato.
- Marcato il generatore locale come sperimentale e subordinato a successiva
  verifica del codice generato.
- Aggiunta metadata di licenza e aggiornati i classifier alle versioni Python
  supportate (`3.11` e `3.12`).
- Aggiornato `uv.lock` per riflettere la separazione delle dipendenze opzionali.
- Resa portabile `claude_desktop_config.json`, eliminando percorsi assoluti legati
  alla macchina dell'autore e usando il comando installato.
- Aggiunto `blender.bat`, che usa `BLENDER_EXECUTABLE` quando definito oppure cerca
  `blender.exe` nel `PATH`, restituendo un errore leggibile se non lo trova.
- I log vengono inviati a stderr e, quando possibile, al file configurabile
  `CADQUERY_MCP_LOG_FILE`, senza contaminare stdout del trasporto MCP.
- Aggiunto `src/config.py` per validare e centralizzare le variabili d'ambiente:
  timeout di esecuzione/rendering, risoluzione, engine, executable Blender,
  modello OpenAI, modalità vision, cache, logging e tariffe di costo.

### Valutazione riproducibile

- Sostituito il vecchio `evaluations/evaluate_verify.py` con un wrapper di
  compatibilità verso il nuovo modulo `evaluations.evaluate`.
- Aggiunto un dataset versionato in `evaluations/cases.json` con 33 scenari:
  primitive, dimensioni errate, parti cave, fori, profili ellittici, staffe,
  snap-fit, tolleranze di stampa, fillet/chamfer, pattern, simmetria, multi-body,
  orientamento, prompt ambigui o contraddittori, modifiche iterative, errori di
  sintassi, import vietati e normalizzazione delle unità.
- Incluse coppie positive/negative molto simili per misurare i falsi positivi e
  impedire che il solo envelope geometrico nasconda feature mancanti.
- La valutazione esegue un passaggio cold e uno warm con visione disabilitata,
  raccoglie metriche per caso e genera report JSON e Markdown.
- Calcolate compile success, valid solid rate, aderenza ai criteri risolti,
  coverage, accuratezza esatta e binaria, precisione, recall, F1, falsi positivi,
  falsi negativi, latenze p50/p95, hit rate della cache e tempi per fase.
- Aggiunta l'opzione `--quality`, che esegue i test prima della valutazione.
- La CLI termina con errore se il false-positive rate raggiunge o supera il 5%.
- Aggiornato `evaluations/latest_evaluation_results.json` al nuovo schema completo
  e aggiunti report baseline/finale in `evaluations/reports`.
- Documentate in `evaluations/ITERATIONS.md` le ipotesi, le regressioni introdotte,
  le decisioni conservate e i risultati delle tre iterazioni di miglioramento.
- Documentati i limiti del baseline storico: evaluator non avviabile su Windows,
  directory casi mancante, chiamata async errata, renderer rimosso e dataset privo
  di esempi negativi confrontabili.

### Risultati registrati

- Suite finale: 33 casi deterministici/offline.
- Compile success sui casi validi: `100,0%`.
- Valid solid rate: `100,0%`.
- Aderenza sui criteri deterministici risolti: `100,0%`.
- Coverage deterministica dei criteri: `80,7%`; i criteri rimanenti restano
  esplicitamente irrisolti.
- Accuratezza esatta dello status: `100,0%`.
- Precisione, recall e F1: `1,000 / 1,000 / 1,000`.
- False-positive e false-negative rate: `0,0% / 0,0%`.
- Latenza cold p50/p95: `1487,0 / 1667,8 ms`.
- Latenza warm p50/p95: `10,8 / 12,2 ms`.
- Riduzione warm p50 rispetto al cold: `99,3%`.
- Cache hit rate nel passaggio warm: `100,0%`.
- Chiamate visive nella valutazione offline: `0`; immagini: `0`; costo: `$0,00`.
- Tempo di import del server ridotto da `7136 ms` nel baseline a una mediana di
  circa `746 ms` dopo il caricamento lazy delle dipendenze di generazione.
- I valori precedenti sono quelli registrati nei report del 2026-07-21 e non
  costituiscono una promessa di prestazioni identiche su hardware differente.

### Test e integrazione continua

- Ampliati i test del server per coprire schemi MCP concreti, file mancanti,
  suffisso errato, match/mismatch dimensionale, orientamento, feature rigide non
  verificabili, prompt contraddittori, generatore opzionale ed export.
- Aggiunti test per normalizzazione di unità e tolleranze e per il divieto di
  inferire unità assenti.
- Aggiunti test AST per sintassi, import e chiamate pericolose e contratto
  `result`/`show_object`.
- Aggiunti test per timeout del worker, invalidazione della cache e indipendenza
  degli hash dei diversi livelli della pipeline.
- Aggiunti test per renderer a quattro viste, timeout Blender, payload visivo a
  dettaglio ridotto e singola chiamata multi-criterio.
- Aggiunti test del dataset per garantire almeno 30 casi completi e la presenza di
  coppie positive/negative comparabili.
- Aggiunti test di integrazione opt-in con CadQuery reale per la verifica
  geometrica e il riuso della cache.
- Aggiunto workflow GitHub Actions `deterministic-quality` su push e pull request.
- La CI installa le dipendenze con lockfile, esegue Ruff, unit test, integrazione
  CadQuery reale e valutazione deterministica offline.

### Documentazione e manutenzione

- Riscritto `README.md` con risultati misurati, installazione core/opzionale,
  comando qualità riproducibile, architettura, contratti MCP, configurazione,
  esempio CadQuery, limiti e backlog prioritizzato.
- Riscritto `CLAUDE.md` come guida compatta per sviluppatori, con comandi,
  invarianti architetturali e disciplina richiesta per regressioni e misure.
- Aggiunto `AGENTS.md` con setup, test, integrazione Windows, funzionalità del
  server e uso dei tool MCP.
- Aggiornato `.gitignore` per escludere workspace temporanei dei test e delle
  valutazioni.

### Modifiche di comportamento da considerare

- I client che accettavano solo `PASS`/`FAIL` devono ora gestire anche
  `INCONCLUSIVE` ed `ERROR`.
- Le dimensioni prive di unità non vengono più assunte implicitamente come
  millimetri.
- Una feature dichiarata ma non dimostrabile non viene più considerata presente.
- Gli script che importano moduli diversi da `cadquery` e `math` vengono rifiutati
  dalla validazione statica.
- Gli script devono esporre il modello tramite `result` o `show_object(...)`.
- STEP è l'artifact geometrico primario della verifica; STL e PNG vengono creati
  in modo lazy.
- Torch e Transformers non fanno più parte dell'installazione core; per usare il
  generatore locale è necessario `uv sync --extra generation`.
- La configurazione client di esempio presuppone che il comando
  `cadquery-mcp-server` sia stato installato, ad esempio con `uv tool install .`.

### Limiti noti e lavoro successivo

- Mancano ancora detector geometrici dedicati per fori passanti/ciechi, cavità,
  spessore parete, simmetria, fillet e chamfer.
- Il percorso visivo richiede Blender disponibile e una chiave OpenAI valida; la
  CI offline non ne verifica la qualità end-to-end.
- Il generatore locale non dispone ancora di un benchmark riproducibile rispetto
  alla generazione del modello host.
- Non è ancora presente una sandbox OS con limiti dedicati di CPU e memoria.
- L'evaluator legacy è mantenuto soltanto come wrapper compatibile; i nuovi report
  devono essere prodotti tramite `python -m evaluations.evaluate`.

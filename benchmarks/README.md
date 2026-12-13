# Benchmark di Persona

| Suite | Report Linux x86-64 | Dati grezzi |
| --- | --- | --- |
| Velocità | [Latenza p50 e p95](results/linux-x86_64.md) | [Campioni e configurazione](results/linux-x86_64.json) |
| Qualità | [Confronto prima e dopo il contesto](results/context-aware-masking.md) | [Esiti per documento e configurazione](results/context-aware-masking.json) |
| Qualità storica | [Report prima delle correzioni](results/quality-linux-x86_64.md) | [Esiti per documento e configurazione](results/quality-linux-x86_64.json) |

## Esecuzione su Windows

Servono il clone di Persona e una portable Windows x64 con ripristino PDF→PDF. Estrai la portable, esegui `Attiva PDF sperimentale.cmd` e, dalla radice del clone, avvia lo script con il Python incluso nella portable. L'attivazione iniziale scarica PyMuPDF. Il benchmark funziona offline.

```powershell
& 'C:\Percorso\Persona\runtime\python.exe' -B .\benchmarks\run.py --json .\benchmark-windows.json
```

Il comando misura la versione inclusa nella portable. Il report registra le versioni e l'impronta del modulo compilato caricato.

## Esecuzione dal sorgente

In un ambiente virtuale con CPython 3.11 o successivo, usa una wheel **approvata** di Anon Core per la tua versione di Python e piattaforma. La wheel viene distribuita separatamente. Il repository fornisce lo script e gli input sintetici.

```sh
python -m pip install --no-index --no-deps /percorso/persona_anon_core-0.1.0-cp312-cp312-linux_x86_64.whl
python -m pip install -e ".[pdf-export]"
python benchmarks/run.py --json benchmark-local.json
```

Il comando esegue entrambe le suite. Passa `--suite speed` o `--suite quality` per eseguirne una sola. Per la velocità, il default è 20 misure per file dopo 2 giri di riscaldamento. Usa `--iterations 1 --warmups 0` per controllare rapidamente che il flusso funzioni. Confronta la latenza sullo stesso hardware e con le stesse dipendenze.

Per il controllo pre-merge sui corpora congelati usa il gate esplicito:

```sh
python benchmarks/run.py --suite quality --check --json benchmark-quality.json
python benchmarks/run.py --suite quality --quality-corpus benchmarks/data/quality-holdout.json --check --json benchmark-holdout.json
```

`--check` esce con codice diverso da zero se precisione, recall o F1 scendono sotto il 100%, se restano valori interi o parziali, se etichette o controlli cambiano, se un ripristino non è esatto, se una prova sui limiti dichiarati fallisce, o se la build di Anon Core non è nel manifest [core-compat.json](core-compat.json). Il manifest è necessario perché la sola versione del core non identifica la build: le misure prima e dopo riportavano entrambe `0.1.0` con hash del motore diversi. Aggiungi una voce al manifest solo insieme al report misurato di quella build e piattaforma.

Il [confronto prima e dopo](results/context-aware-masking.md) documenta gli effetti del riconoscimento del contesto in Excel e delle nuove regole. Per ripetere i due casi di latenza usa `--suite speed --case contatti.xlsx --case preventivo-01.pdf`.

## Velocità

- I cinque [file sintetici](data/) contengono indirizzi `example.test` numerati. Il PDF è nativo, con testo selezionabile e semplici righe grafiche. Il corpus misura la velocità su questi documenti.
- Ogni iterazione crea un vault temporaneo con i parametri Argon2id predefiniti. Lo script cronometra le stesse operazioni del backend desktop: revisione, conferma del mascheramento e ripristino con il file mascherato come riferimento. I tempi includono l'apertura del vault, il parsing, la scrittura e la verifica eseguita da Persona.
- Per entrambi i PDF lo script misura l'export impaginato. Aggiunge poi una nota alla copia da ripristinare. Controlla che l'output abbia il formato previsto, che tutti gli indirizzi siano mascherati e poi ripristinati e che PDF, numero di pagine e nota siano preservati.
- Il totale somma le tre misure di ogni giro. Restano fuori dal cronometro l'avvio di Python, il browser, la creazione del vault, la preparazione della risposta simulata e le verifiche eseguite dallo script. **p50** è la mediana. **p95** usa il valore d'ordine di rango `ceil(0.95 × N)`. Tutti i tempi sono in millisecondi.

## Qualità

Il [corpus annotato](data/quality.json) genera casi sintetici in TXT, Markdown, DOCX, XLSX e PDF. Include documenti con dati misti, valori ripetuti, nomi Word divisi tra più porzioni di testo e un documento con soli codici, date e importi da preservare. Ogni caso parte da un vault vuoto. Lo script accetta tutte le proposte di mascheramento automatico, senza correzioni manuali.

Il [secondo corpus](data/quality-holdout.json) contiene altri cinque casi annotati prima di cambiare le regole di mascheramento. Si esegue con `--suite quality --quality-corpus benchmarks/data/quality-holdout.json`.

Il [terzo corpus](data/quality-holdout-v2.json) è un nuovo holdout annotato prima di ulteriori modifiche alle regole, con ragioni sociali con `&` e forme societarie varie, nomi accentati anche in Unicode decomposto, codici lotto simili a telefoni, un modulo Excel con etichetta ambigua “Cliente” e run Word spezzati. Non è ancora stato misurato: la prima esecuzione va pubblicata così com'è, senza `--check` e senza tarare le regole sui singoli esempi. Solo dopo si correggono eventuali cause generali e si prepara un holdout successivo.

- **Precisione, recall e F1.** Una proposta corrisponde all'annotazione quando categoria e valore completo coincidono per la stessa occorrenza. La precisione è la quota di proposte esatte. Il recall è la quota di occorrenze annotate rilevate esattamente. F1 combina le due misure. Una proposta parziale o con categoria diversa conta sia come proposta in più sia come occorrenza mancata. Le misure complessive aggregano prima i conteggi.
- **Output mascherato.** Lo script riapre il file e controlla i campi annotati. Conta i valori ancora presenti per intero e quelli che non sono stati sostituiti integralmente con un segnaposto della categoria attesa. Verifica anche le etichette dei campi e i valori di controllo. I conteggi dei valori residui riguardano il testo ispezionato nei file effettivamente prodotti.
- **Ripristino.** Lo script confronta il testo e i valori delle righe ripristinate con quelli di partenza, normalizzando spazi e Unicode. Nei PDF verifica anche che resti la nota inserita dopo la mascheratura. Questo esito è indipendente dalla copertura della mascheratura.
- **Limiti dichiarati.** Due prove aggiuntive controllano che il PDF scansito venga rifiutato per l'export impaginato e che Excel segnali gli identificativi in celle numeriche. Queste prove hanno un esito dedicato.

Il corpus consente di ripetere il confronto sulle stesse condizioni. I risultati descrivono questi esempi e le superfici testuali ispezionate, con denominatori piccoli per alcune categorie. Per valutare altri documenti aggiungi casi annotati e registra i risultati del nuovo corpus separatamente.

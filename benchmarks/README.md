# Benchmark delle prestazioni di Persona

[Risultati Linux x86-64](results/linux-x86_64.md) · [Campioni grezzi e configurazione](results/linux-x86_64.json)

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

Usa `--iterations 1 --warmups 0` per una prova veloce. Il default è 20 misure per file dopo 2 giri di riscaldamento. Esegui le prove sullo stesso hardware e con le stesse dipendenze per confrontare due versioni.

## Metodo

- I cinque [file sintetici](data/) contengono indirizzi `example.test` numerati. Il PDF è nativo, con testo selezionabile e semplici righe grafiche. Il corpus misura la velocità su questi documenti.
- Ogni iterazione crea un vault temporaneo con i parametri Argon2id predefiniti. Lo script cronometra le stesse operazioni del backend desktop: revisione, conferma del mascheramento e ripristino con il file mascherato come riferimento. I tempi includono l'apertura del vault, il parsing, la scrittura e la verifica eseguita da Persona.
- Per entrambi i PDF lo script misura l'export impaginato. Aggiunge poi una nota alla copia da ripristinare. Controlla che l'output abbia il formato previsto, che tutti gli indirizzi siano mascherati e poi ripristinati e che PDF, numero di pagine e nota siano preservati.
- Il totale somma le tre misure di ogni giro. Restano fuori dal cronometro l'avvio di Python, il browser, la creazione del vault, la preparazione della risposta simulata e le verifiche eseguite dallo script. **p50** è la mediana. **p95** usa il valore d'ordine di rango `ceil(0.95 × N)`. Tutti i tempi sono in millisecondi.

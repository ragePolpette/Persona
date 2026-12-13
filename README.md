# Persona

Persona sostituisce i dati sensibili con segnaposto prima di condividere un documento, per esempio con un servizio AI. Può poi ripristinare i valori nella risposta o nel documento modificato usando il vault cifrato del progetto. Il motore usa regole deterministiche e la struttura dei documenti. Il mascheramento e il ripristino avvengono sul dispositivo, attraverso un'interfaccia nel browser locale o la CLI.

[Benchmark](#benchmark) · [Demo web con esempi sintetici](demo/README.md) · [Licenza MIT](LICENSE)

- File supportati: TXT, Markdown, DOCX, XLSX e PDF con testo estraibile. Un extra abilita l'esportazione sperimentale in PDF. La CLI esporta i PDF in TXT senza `--pdf-output`.
- Lo stesso progetto conserva le associazioni tra valori e segnaposto. Usa il documento effettivamente condiviso per limitare il ripristino ai suoi segnaposto e individuare quelli mancanti.
- I vault esistenti si aprono con la stessa password e si trovano sotto `~/.persona/projects` o `PERSONA_HOME/projects`.

## Windows portatile

Estrai l'intero ZIP e apri `Avvia Persona.cmd`. Si apre il browser predefinito su un indirizzo locale. La portable include il runtime Python e il motore compilato. La cartella `Esempi` contiene una prova sintetica che funziona offline.

## Esecuzione dal sorgente

Installa la wheel approvata per il Python e il sistema in uso, poi installa Persona in un ambiente virtuale. L'extra `pdf` attiva l'estrazione dai PDF.

```sh
python -m pip install --no-index --no-deps path/to/compiled-core.whl
python -m pip install ".[pdf]"
python -m persona.desktop
```

Per usare la CLI avvia `persona --help` o `persona.cmd --help` dalla portable.

Per ricostruire la portable x64 da Linux, macOS o Windows, usa la wheel approvata di Anon Core per CPython 3.13 Windows x64. Il comando produce `dist/Persona-Windows-x64.zip`.

```sh
python scripts/build_portable.py --core-wheel path/to/persona_anon_core-0.1.0-cp313-cp313-win_amd64.whl
```

Il mockup dell'interfaccia si può generare con `python scripts/build_mockup.py` usando il solo codice di questo repository.

### Esportazione PDF sperimentale

In un ambiente locale di sviluppo con Anon Core, installa l'extra e richiedi esplicitamente l'output PDF.

```sh
python -m pip install ".[pdf-export]"
persona anonymize documento.pdf -p progetto --pdf-output
```

Dall'interfaccia locale, dopo l'attivazione, **PDF impaginato · sperimentale** è il formato di uscita predefinito quando mascheri un PDF. Puoi scegliere TXT dal menu.

Il motore mantiene le dimensioni e l'aspetto delle pagine compatibili. Rimuove i caratteri selezionati, disegna i segnaposto al loro posto e crea un nuovo PDF con pagine raster a 200 dpi e testo selezionabile. Link, metadati e allegati del sorgente vengono scartati. I segnaposto restano utilizzabili tramite il vault locale.

Per ripristinare un PDF, carica il PDF mascherato o la risposta in PDF nello stesso progetto. Persona sostituisce i segnaposto nel documento caricato e restituisce un PDF. Nel caso di un export raster di Persona ridisegna le righe interessate. Il ripristino richiede testo selezionabile e il motore PDF attivo.

Il prototipo è pensato per PDF nativi con testo orizzontale, anche con tabelle semplici. Rimuove le piccole immagini separate dal testo, come i loghi. Blocca l'output per scansioni, immagini grandi o sovrapposte al testo, moduli, firme, annotazioni e sostituzioni che superano lo spazio disponibile. In questi casi puoi scegliere TXT, dove il testo è estraibile.

Su Windows portable, avvia `Attiva PDF sperimentale.cmd` e riapri Persona. L'attivazione scarica e verifica PyMuPDF una volta sola. L'elaborazione dei documenti avviene offline.

Durante il mascheramento, Persona verifica il contenuto che può leggere e segnala gli elementi che richiedono un controllo manuale, come immagini, grafici e numeri salvati come celle numeriche in Excel. Rivedi il risultato prima di condividerlo.

## Benchmark

Il benchmark misura sia la latenza del giro completo sia la qualità su un corpus sintetico annotato. Il report di qualità include precisione e recall per categoria, valori lasciati interi o in parte visibili, preservazione dei campi di controllo e ripristino del testo.

[Come eseguirlo dalla portable o dal sorgente](benchmarks/README.md) · [Risultati di velocità](benchmarks/results/linux-x86_64.md) · [Risultati di qualità](benchmarks/results/quality-linux-x86_64.md)

## Licenza

Il codice in questo repository, incluso il modulo PDF e gli script del benchmark, è distribuito con [licenza MIT](LICENSE). Il sorgente di Anon Core risiede in un repository separato. La portable distribuisce il motore compilato. Per l'export PDF, la dipendenza opzionale [PyMuPDF ha licenza AGPL o commerciale](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright).

[Note sul vault e l'architettura](docs/design.md) · [Avvio e confini HTTP](docs/local-and-http.md) · [Segnalazioni di sicurezza](SECURITY.md)

# Persona

Persona maschera i dati sensibili prima di condividere un documento e può ripristinare i valori usando il vault locale del progetto. L'app funziona sul dispositivo, con interfaccia browser locale e CLI.

- File supportati: TXT, Markdown, DOCX, XLSX e PDF con testo estraibile. I PDF generano un TXT UTF-8.
- Lo stesso progetto conserva le associazioni tra valori e segnaposto. Usa il documento effettivamente condiviso per limitare il ripristino ai suoi segnaposto e individuare quelli mancanti.
- I vault esistenti si aprono con la stessa password e si trovano sotto `~/.persona/projects` o `PERSONA_HOME/projects`.

## Windows portatile

Estrai l'intero ZIP e apri `Avvia Persona.cmd`. Si apre il browser predefinito su un indirizzo locale. La cartella `Esempi` contiene una prova sintetica senza servizi esterni.

Questo repository contiene l'applicazione. La build usa una wheel compilata del motore fornita separatamente. La demo dell'interfaccia si può generare senza la wheel:

```sh
python scripts/build_mockup.py
```

Per ricostruire la portable x64 da Linux, macOS o Windows, usa una wheel approvata di Anon Core per CPython 3.13 Windows x64. Il comando produce `dist/Persona-Windows-x64.zip`:

```sh
python scripts/build_portable.py --core-wheel path/to/persona_anon_core-0.1.0-cp313-cp313-win_amd64.whl
```

## Esecuzione dal sorgente

Installa la wheel approvata per il Python e il sistema in uso, poi installa Persona in un ambiente virtuale. L'extra `pdf` attiva l'estrazione dai PDF.

```sh
python -m pip install --no-index --no-deps path/to/compiled-core.whl
python -m pip install ".[pdf]"
python -m persona.desktop
```

Per usare la CLI avvia `persona --help` o `persona.cmd --help` dalla portable.

Durante il mascheramento, Persona verifica il contenuto che può leggere e segnala gli elementi che richiedono un controllo manuale, come immagini, grafici e numeri salvati come celle numeriche in Excel. Rivedi il risultato prima di condividerlo.

[Note sul vault e l'architettura](docs/design.md) · [Avvio e confini HTTP](docs/local-and-http.md) · [Segnalazioni di sicurezza](SECURITY.md)

# Persona

Persona sostituisce i dati sensibili con segnaposto prima di condividere un documento, per esempio con un servizio AI. Può poi ripristinare i valori nella risposta o nel documento modificato usando il vault cifrato del progetto. Il motore usa regole deterministiche e la struttura dei documenti. Il mascheramento e il ripristino avvengono sul dispositivo, attraverso un'interfaccia nel browser locale o la CLI.

[Benchmark](#benchmark) · [Demo web con esempi sintetici](demo/README.md) · [Licenza MIT](LICENSE)

![Interfaccia locale di Persona durante la revisione dei dati rilevati in un documento sintetico](docs/images/persona-revisione.svg)

*Revisione dei dati rilevati prima del mascheramento, con dati sintetici di esempio.*

- File supportati: TXT, Markdown, DOCX, XLSX e PDF con testo estraibile. I PDF mascherati restano PDF impaginati e ricercabili, nell'interfaccia e nella CLI; nella CLI usa `--txt-output` per ottenere invece un TXT.
- Conserva la copia mascherata esatta generata da Persona. Il ripristino verifica che sia registrata nel vault e usa solo i segnaposto associati a quell'export.
- I vault esistenti si aprono con la stessa password e vengono aggiornati al primo salvataggio. Si trovano sotto `~/.persona/projects` o `PERSONA_HOME/projects`. Per trasferirli conserva insieme il file `.vault` e il suo `.vault.head`.

## Windows portatile

Estrai l'intero ZIP e apri `Avvia Persona.cmd`. Si apre il browser predefinito su un indirizzo locale. La portable include il runtime Python e il motore compilato. La cartella `Esempi` contiene una prova sintetica che funziona offline.

Persona chiede la password per ogni operazione sul vault e svuota il campo dopo l'uso. **Blocca e chiudi** revoca la sessione locale. L'app si blocca dopo cinque minuti senza richieste. Se un agente ha accesso al PC, eseguilo con un account o in una sandbox separati e dagli la sola copia mascherata.

## Windows installabile

`Persona-Setup-Windows-x64.exe` installa Persona per l'utente corrente e aggiunge **Invia a → Persona per AI** in Esplora file. Su Windows 11 il menu **Invia a** è sotto **Mostra altre opzioni**. Seleziona un file, indica un progetto esistente e inserisci la password. Persona salva la copia verificata in `%LOCALAPPDATA%\Persona\AI` e copia il percorso negli appunti. Conserva quella copia per il ripristino. La disinstallazione rimuove il collegamento.

Per compilare il setup su Windows usa Inno Setup 6.3 o successivo e la stessa wheel approvata della portable.

```powershell
python scripts/build_installer.py --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" --core-wheel path/to/persona_anon_core-0.1.0-cp313-cp313-win_amd64.whl
```

## Ubuntu

Il workflow **Linux wheel** compila e verifica la wheel di Persona su Ubuntu 24.04 x86-64 con Python 3.12. Scarica la wheel dall'artefatto `Persona-Linux-x64` nelle Actions di questo repository. Procurati la wheel compilata di Anon Core per la stessa piattaforma tramite gli artifact del repository privato.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps ./persona_anon_core-0.1.0-cp312-cp312-linux_x86_64.whl
python -m pip install ./persona-0.2.0-py3-none-any.whl
python -m persona.desktop
```

Per eseguire il servizio demo, usa i file della directory `demo` del repository e segui le [istruzioni di avvio](demo/README.md).

## Esecuzione dal sorgente

Installa la wheel approvata per il Python e il sistema in uso, poi installa Persona in un ambiente virtuale. Il supporto PDF è incluso nelle dipendenze standard.

```sh
python -m pip install --no-index --no-deps path/to/compiled-core.whl
python -m pip install .
python -m persona.desktop
```

Per usare la CLI avvia `persona --help` o `persona.cmd --help` dalla portable.

Per ripristinare una risposta modificata usa `persona restore risposta.txt --sent copia-mascherata.txt -p progetto`. Indica la copia originale registrata da Persona. Gli export precedenti a questa versione vanno rigenerati dal documento originale per registrare il riferimento. Per i file di testo, il risultato ripristinato è un TXT. Per Office o PDF usa una copia passiva della risposta, priva di formule, campi attivi o riferimenti esterni.

La CLI chiede la password nel terminale. Le nuove passphrase e quelle impostate con `persona rekey` richiedono almeno 15 caratteri. Usa `persona recover percorso/progetto.vault.bak -p recuperato` per recuperare un backup in un nuovo progetto.
Per ricostruire la portable x64 da Linux, macOS o Windows, usa la wheel approvata di Anon Core per CPython 3.13 Windows x64. Il comando produce `dist/Persona-Windows-x64.zip`.

```sh
python scripts/build_portable.py --core-wheel path/to/persona_anon_core-0.1.0-cp313-cp313-win_amd64.whl
```

Il mockup dell'interfaccia si può generare con `python scripts/build_mockup.py` usando il solo codice di questo repository.

### Esportazione PDF

Mascherando un PDF, **PDF impaginato** è il formato di uscita predefinito, nell'interfaccia locale e nella CLI. Puoi scegliere TXT dal menu dell'interfaccia o con `--txt-output` nella CLI (`--stdout` e `--force` producono anch'essi testo).

```sh
persona anonymize documento.pdf -p progetto
persona anonymize documento.pdf -p progetto --txt-output
```

Il motore mantiene le dimensioni e l'aspetto delle pagine compatibili. Rimuove i caratteri selezionati, disegna i segnaposto al loro posto e crea un nuovo PDF con pagine raster a 200 dpi e testo selezionabile. Link, metadati e allegati del sorgente vengono scartati. I segnaposto restano utilizzabili tramite il vault locale.

Per ripristinare un PDF, carica il PDF mascherato o la risposta in PDF nello stesso progetto. Persona sostituisce i segnaposto nel documento caricato e restituisce un PDF. Nel caso di un export raster di Persona ridisegna le righe interessate. Il ripristino richiede testo selezionabile.

L'esportazione è pensata per PDF nativi con testo orizzontale, anche con tabelle semplici. Rimuove le piccole immagini separate dal testo, come i loghi. Blocca l'output per scansioni, immagini grandi o sovrapposte al testo, moduli, firme, annotazioni e sostituzioni che superano lo spazio disponibile. In questi casi puoi scegliere TXT, dove il testo è estraibile.

La portable Windows include già tutto il necessario per il PDF: nessuna attivazione e nessun download. L'elaborazione dei documenti avviene offline.

Durante il mascheramento, Persona verifica il contenuto che può leggere e segnala gli elementi che richiedono un controllo manuale, come immagini, grafici e numeri salvati come celle numeriche in Excel. Rivedi il risultato prima di condividerlo.

## Benchmark

Qualità del rilevamento su due corpora sintetici annotati (66 occorrenze sensibili in 18 documenti TXT, Markdown, DOCX, XLSX e PDF), misurata su Linux x86-64:

| Categoria | Rilevati esattamente | Precisione | Recall | F1 |
| --- | ---: | ---: | ---: | ---: |
| **Totale** | **66/66** | **100,0%** | **100,0%** | **100,0%** |
| ALTRO | 1/1 | 100,0% | 100,0% | 100,0% |
| AZIENDA | 9/9 | 100,0% | 100,0% | 100,0% |
| CF | 1/1 | 100,0% | 100,0% | 100,0% |
| EMAIL | 17/17 | 100,0% | 100,0% | 100,0% |
| IBAN | 3/3 | 100,0% | 100,0% | 100,0% |
| INDIRIZZO | 5/5 | 100,0% | 100,0% | 100,0% |
| PERSONA | 17/17 | 100,0% | 100,0% | 100,0% |
| PIVA | 3/3 | 100,0% | 100,0% | 100,0% |
| TELEFONO | 9/9 | 100,0% | 100,0% | 100,0% |
| URL | 1/1 | 100,0% | 100,0% | 100,0% |

Tutti i valori attesi sono stati mascherati integralmente, tutte le 104 etichette dei campi sono state preservate e tutti i 18 documenti sono stati ripristinati come atteso. I punteggi descrivono questi corpora sintetici dichiarati, non una garanzia su documenti arbitrari.

[Come eseguirlo dalla portable o dal sorgente](benchmarks/README.md) · [Risultati di velocità](benchmarks/results/linux-x86_64.md) · [Report di qualità completo](benchmarks/results/context-aware-masking.md) · [Dati grezzi](benchmarks/results/context-aware-masking.json)

## Licenza

Il codice in questo repository, incluso il modulo PDF e gli script del benchmark, è distribuito con [licenza MIT](LICENSE). Il sorgente di Anon Core risiede in un repository separato. La portable distribuisce il motore compilato. Per l'export PDF, la dipendenza [PyMuPDF ha licenza AGPL o commerciale](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright); la portable la include.

[Note sul vault e l'architettura](docs/design.md) · [Avvio e confini HTTP](docs/local-and-http.md) · [Segnalazioni di sicurezza](SECURITY.md)

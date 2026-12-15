# Persona

Persona toglie i dati sensibili da un documento prima che tu lo passi a un'AI, e li rimette al loro posto nella risposta.

Nomi, email, telefoni, indirizzi, codici fiscali, partite IVA e IBAN diventano segnaposto come `[PERSONA_1]` o `[EMAIL_3]`. La corrispondenza tra segnaposto e valori reali resta in un vault cifrato sul tuo PC. Tutto avviene in locale: nessun documento lascia il dispositivo.

**[Prova la demo online](https://ragepolpette.github.io/Persona/)** · **[Scarica l'ultima versione](https://github.com/ragePolpette/Persona/releases/latest)** · [Benchmark](#benchmark) · [Licenza MIT](LICENSE)

![Interfaccia locale di Persona durante la revisione dei dati rilevati in un documento sintetico](docs/images/persona-revisione.svg)

*Revisione dei dati rilevati prima del mascheramento (dati sintetici).*

## Come funziona

1. **Maschera.** Carichi il documento, rivedi cosa è stato rilevato e scarichi la copia mascherata.
2. **Usa l'AI.** Passi la copia mascherata a ChatGPT, Claude o a un agente.
3. **Ripristina.** Carichi la risposta nello stesso progetto e Persona rimette i valori originali.

Il rilevamento usa regole deterministiche e la struttura del documento (etichette dei campi, tabelle, intestazioni), non un modello AI. Dopo il mascheramento Persona ricontrolla il risultato e segnala ciò che non può verificare da sola, come immagini, grafici o numeri salvati come celle numeriche in Excel. **Rivedi sempre la copia prima di condividerla.**

**Formati supportati:** TXT, Markdown, DOCX, XLSX e PDF con testo selezionabile. Ogni formato resta tale: un PDF diventa un PDF impaginato e ricercabile (o, se preferisci, un TXT). Le scansioni non sono supportate. [Dettagli e limiti dell'export PDF](docs/pdf.md).

## Installazione

### Windows

Scarica `Persona-Windows-x64.zip` dalle [release](https://github.com/ragePolpette/Persona/releases/latest), estrai tutto il contenuto e apri `Avvia Persona.cmd`. Si apre il browser su un indirizzo locale. Python e tutte le dipendenze sono inclusi, e funziona anche offline.

Nella cartella `Esempi` c'è un documento sintetico per fare un giro completo di prova.

### Linux (Ubuntu 24.04)

Scarica `Persona-Linux-x64.zip` dalle [release](https://github.com/ragePolpette/Persona/releases/latest). Contiene le wheel di Persona e del motore; servono Python 3.12, `venv` e `pip`.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install --no-index --no-deps ./persona_anon_core-*.whl
python -m pip install ./persona-*.whl
python -m persona.desktop
```

## Uso da riga di comando

La CLI è inclusa in entrambe le versioni (`persona.cmd` nella cartella della portable Windows).

```sh
persona init -p clienti                                   # crea un progetto con vault cifrato
persona anonymize contratto.docx -p clienti               # maschera, ricontrolla e scrive la copia
persona anonymize contratto.docx -p clienti --review      # conferma ogni rilevamento
persona restore risposta.docx --sent copia-mascherata.docx -p clienti
persona --help                                            # tutti i comandi
```

Altri comandi utili: `glossary add` per mascherare sempre un nome specifico (es. un cliente), `allow add` per lasciare sempre visibile un valore, `verify` per controllare un file prima di condividerlo, `share` per preparare una copia in una cartella visibile a un agente.

## Sicurezza e vault

- **Conserva la copia mascherata.** Il ripristino accetta solo copie registrate nel vault e usa solo i segnaposto di quell'export.
- **Passphrase di almeno 15 caratteri.** Viene chiesta a ogni operazione sul vault e non viene conservata. L'interfaccia si blocca dopo cinque minuti di inattività; **Blocca e chiudi** termina la sessione.
- **Dove sono i vault:** `~/.persona/projects` (o `PERSONA_HOME/projects`). Per spostarli copia insieme il file `.vault` e il suo `.vault.head`. Un backup si recupera con `persona recover progetto.vault.bak -p recuperato`.
- **Agenti con accesso al PC:** eseguili con un account o in una sandbox separati e dagli solo la copia mascherata.
- Per il ripristino di file Office o PDF usa una copia "passiva" della risposta: Persona blocca documenti con formule, campi attivi o collegamenti esterni.

Approfondimenti: [vault e architettura](docs/design.md) · [avvio e confini HTTP](docs/local-and-http.md) · [segnalazioni di sicurezza](SECURITY.md).

## Benchmark

Su due corpora sintetici annotati (18 documenti TXT, Markdown, DOCX, XLSX e PDF, 66 dati sensibili di 10 categorie) Persona rileva e maschera tutte le occorrenze, senza falsi positivi, preserva tutte le 104 etichette dei campi e ripristina correttamente tutti i documenti.

Sono corpora sintetici costruiti per questo progetto: il risultato non è una garanzia su documenti arbitrari.

[Report di qualità](benchmarks/results/context-aware-masking.md) · [Velocità](benchmarks/results/linux-x86_64.md) · [Come eseguirlo](benchmarks/README.md)

## Sviluppo

Il motore di rilevamento (Anon Core) è distribuito solo in forma compilata e il suo sorgente è in un repository separato: per eseguire Persona dal sorgente serve la sua wheel per la tua piattaforma.

```sh
python -m pip install --no-index --no-deps path/to/persona_anon_core-*.whl
python -m pip install -e ".[dev]"
python -m persona.desktop
```

Build della portable, del setup Windows (con la voce **Invia a → Persona per AI** in Esplora file) e del mockup: [docs/build.md](docs/build.md). Demo web: [demo/README.md](demo/README.md). Contributi: [CONTRIBUTING.md](CONTRIBUTING.md).

## Licenza

Il codice di questo repository è distribuito con [licenza MIT](LICENSE). Anche il motore Anon Core è MIT: viene distribuito in forma compilata e il suo sorgente non è pubblico. Tutte le altre dipendenze, incluse quelle per il PDF (pdfminer.six, PDFium tramite pypdfium2, Pillow, ReportLab), hanno licenze permissive: le versioni scaricabili contengono il file `THIRD_PARTY_NOTICES.txt` con i testi completi.

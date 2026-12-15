# Migrazione: rimuovere PyMuPDF da Persona

Documento di lavoro per chi esegue la migrazione (sviluppatore o agente)
senza contesto pregresso. Scritto il 15 dicembre 2026, a valle dello spike
in questa cartella (PR #14, branch `spike/replace-pymupdf`).

**Obiettivo finale:** Persona distribuito (portable Windows, pacchetto
Linux, demo server) senza PyMuPDF/MuPDF, con la feature PDF standard
intatta, Anon Core chiuso e repo MIT.

**Stima:** 3–5 giornate di lavoro focalizzato.

---

## 1. Perché

- Persona è MIT (`LICENSE` in radice), ma il motore di rilevamento
  **Anon Core è proprietario**, distribuito solo come wheel compilata
  dentro la portable.
- **PyMuPDF è dual-licensed AGPL-3.0 o licenza commerciale Artifex.**
  Distribuirlo dentro uno ZIP/installer insieme ad Anon Core chiuso è,
  nella lettura prevalente e in quella dichiarata da Artifex, la
  distribuzione di un'opera combinata: sotto AGPL andrebbe offerto il
  Corresponding Source completo (incluso Anon Core) e licenziato il
  combinato sotto AGPL. Con Anon Core chiuso non è soddisfacibile.
  Dichiarare il problema in README/LEGGIMI (già fatto) non lo risolve.
- La demo pubblica aggiunge il rischio §13 AGPL (network use) se
  PyMuPDF è importato nel processo che risponde via rete.
- PyMuPDF è **l'unico copyleft forte** dello stack: tutto il resto
  (pdfminer.six, cryptography, lxml, argon2, typer, transitive, CPython
  embeddable) è permissivo e richiede solo notice conservate.
- Alternative scartate: licenziare tutto AGPL (incompatibile con Anon
  Core chiuso), licenza commerciale Artifex (costo ricorrente, prezzo
  non pubblico; resta un piano B da preventivo), PDF opzionale scaricato
  dall'utente (confine legale incerto, UX peggiore).

Fonti: https://pymupdf.io/licensing ·
https://opensource.org/license/agpl-3-0 ·
https://pypdfium2-team.github.io/pypdfium2/readme.html

## 2. Stato dello spike (già fatto, in questa cartella)

Prototipo `raster_pdf.py` (~330 righe), design **raster-first con doppia
rasterizzazione**, stesso motore per maschera e ripristino:

1. pdfminer.six estrae glifi con bbox, origine baseline
   (`LTChar.matrix`), dimensione e colore (`graphicstate.ncolor`).
2. pypdfium2 rasterizza la pagina a 200 DPI.
3. Pillow copre le bbox sensibili con colore di sfondo campionato.
4. ReportLab costruisce una pagina intermedia: immagine coperta + testo
   sostitutivo visibile (Helvetica base14, scalato orizzontalmente).
5. La pagina intermedia viene rasterizzata di nuovo: la sostituzione
   diventa pixel, nessun font TTF da bundlare.
6. ReportLab costruisce la pagina finale: immagine + layer di testo
   invisibile (render mode 3) con le righe modificate.
7. Read-back con pdfminer.six: testo modificato presente, testo
   sostituito assente anche nei byte grezzi.

**Esiti:** test standalone `test_raster_pdf.py` **6/6** (maschera 2 pagine
con link/metadati scartati, ripristino, ripristino con accenti, rifiuto
pagina ruotata, rifiuto annotazione testo, sostituzione senza
posizione). Controllo visivo pulito. Ruff pulito.

**Confronto** (input sintetico 10 pagine A4, 2 sostituzioni/pagina,
mediana 5 run, `bench_compare.py`):

| | PyMuPDF attuale | Spike |
|---|---|---|
| Tempo | 2,2 s | 5,1 s (~2,3×) |
| Dimensione output | 2,0 MB | 3,1 MB (~1,5×) |
| Testo estraibile corretto | sì | sì |

Cause: doppia rasterizzazione (rumore di ricampionamento, compressione
PNG peggiore) e pdfminer più lento di MuPDF nell'estrazione.

**Dipendenze nuove** (wheel CPython 3.13 Windows x64 e Linux x86_64
verificate):

| Pacchetto | Licenza | Wheel Win | Wheel Linux |
|---|---|---|---|
| pypdfium2 5.15.2 | BSD-3 / Apache-2.0 | 4,0 MB | 3,9 MB |
| Pillow 13.0.0 (Linux 12.2.0) | MIT-CMU | 7,0 MB | 7,8 MB |
| ReportLab 5.1.3 | BSD | 2,0 MB | 2,0 MB |
| **Totale aggiunto** | | **~13 MB** | **~14 MB** |
| PyMuPDF 1.28.2 rimosso | AGPL | 19 MB | — |

Bilancio portable: circa **−6 MB** compressi. pdfminer.six è già
dipendenza. ReportLab è già dipendenza dev (`reportlab>=4.2,<5.0`):
va promossa a runtime e allineata la versione tra dev e runtime.

## 3. Mappa del codice attuale da sostituire

### `persona_pdf/__init__.py` (311 righe) — export/maschera

API pubblica da mantenere identica (i chiamanti non devono cambiare):

- `PdfExportError(ValueError)`
- `Replacement` (dataclass: start, end, text)
- `PdfSource(data: bytes)` con `.pages`, `.image_pages`,
  `.render(replacements: Mapping[int, Sequence[Replacement]]) -> bytes`

Interni PyMuPDF da riscrivere: `_lines` (`get_text("rawdict")`),
`_check_page` (rotazione, XObject, annotazioni, `get_drawings`,
`get_image_info`, `is_form_pdf`, `get_sigflags`, `get_ocgs`, Encrypt,
`xref_get_keys`, `get_texttrace`), `_remove_images`/`_remove_text`
(`add_redact_annot` + `apply_redactions`), `_draw_replacement`,
`_add_searchable_line` (`TextWriter` render mode 3 + morph),
`PdfSource._inspect`/`_render` (`get_pixmap(dpi=200)`, `Font.text_length`).

### `persona_pdf/restore.py` (206 righe) — ripristino PDF→PDF

API: `PdfRestoreSource(data)` con `.pages`, `.image_pages`, `.render(...)`.
Interni: `_full_page_image`, `_background`, `_right_boundary`,
`_placement`, `_place_text`, `_image_rows`, `_restore_page`.
Comportamento attuale da decidere (vedi §6): preserva grafica vettoriale
e pagine non modificate bit a bit.

### Chiamanti e riferimenti fuori da `persona_pdf/`

| File | Uso attuale | Azione |
|---|---|---|
| `persona/documents.py` | importa `PdfSource`/`PdfRestoreSource`; `require_passive_restore()` usa `pymupdf` diretto per chiavi attive nel catalogo (`xref_get_keys`, `pdf_catalog`, scansione xref); messaggi d'errore citano PyMuPDF | riscrivere `require_passive_restore` senza PyMuPDF (pikepdf o parsing mirato); aggiornare messaggi |
| `persona/local_app.py` | `find_spec("pymupdf")` per flag `pdf_output` e testo `pdfSetup` | puntare al nuovo stack (es. `find_spec("pypdfium2")`) o rimuovere il gate se PDF è sempre disponibile |
| `pyproject.toml` | `PyMuPDF>=1.26.6,<2` in dependencies; ReportLab solo dev | sostituire con pypdfium2, Pillow, ReportLab runtime |
| `scripts/portable-windows.lock` | pin `pymupdf==1.28.2` con hash | rigenerare lock senza PyMuPDF, con hash delle nuove wheel |
| `scripts/build_portable.py` | copia `persona` + `persona_pdf`, LICENSE.txt | includere `THIRD_PARTY_NOTICES` (vedi §8); verificare che resti la licenza CPython embeddable |
| `scripts/portable/LEGGIMI.txt` | dichiara PyMuPDF AGPL incluso | rimuovere/riscrivere |
| `README.md` (§ Licenza) | dichiara PyMuPDF AGPL nella portable | aggiornare a migrazione fatta |
| `benchmarks/files.py`, `benchmarks/quality.py`, `benchmarks/run.py` | `import pymupdf` per generare/leggere PDF sintetici e check dipendenze | sostituire con ReportLab (generazione) + pdfminer/pypdfium2 (lettura); aggiornare lista pacchetti in `run.py` |
| `tests/test_pdf_export.py` | specifica di comportamento; usa PyMuPDF per costruire input e verificare output (Pixmap, Rect, link) | riscrivere fixture/verifiche con ReportLab + pdfminer/pypdfium2 mantenendo le asserzioni |
| `tests/test_cli.py`, `tests/test_documents_text.py`, `tests/test_local_app.py` | `importorskip("pymupdf")` per generare PDF di prova | sostituire generazione con ReportLab; rimuovere skip |
| `demo/` | `requirements.txt`: gunicorn + openpyxl; il server installa Persona con le sue dipendenze | dopo la migrazione verificare che lo stack demo non contenga più PyMuPDF (vedi §8) |

Nota: i risultati storici in `benchmarks/results/*.md` citano PyMuPDF
come ambiente di misura: **non** vanno riscritti, sono record storici.

## 4. Piano passo-passo

Lavora su un branch dedicato da `main` aggiornato (es.
`feat/pdf-without-pymupdf`), PR verso `main`, merge solo dopo review di
Gianmarco. Ogni passo chiude con i suoi criteri prima del successivo.

### Passo 1 — Motore raster in produzione (0,5–1 g)
Promuovi `spikes/pdf_raster/raster_pdf.py` a implementazione di
`persona_pdf/__init__.py` mantenendo API pubblica identica
(`PdfSource`, `Replacement`, `PdfExportError`, `.pages`, `.image_pages`).
- Criteri: `persona/documents.py` invariato nei chiamanti; spike test
  adattati e verdi; nessun `import pymupdf` in `persona_pdf/__init__.py`.

### Passo 2 — Ripristino (0,5–1 g)
Implementa `PdfRestoreSource` sullo stesso motore, secondo la decisione
§6. Se si accetta la rasterizzazione completa, è quasi gratis (lo spike
lo fa già). Se si vuole preservare il vettoriale, serve un percorso
separato (pikepdf per copiare pagine intatte + raster solo sulle pagine
modificate): stimare a parte.
- Criteri: test di ripristino esistenti verdi o aggiornati con
  motivazione esplicita nella PR.

### Passo 3 — Controlli di sicurezza (1–1,5 g)
Replica i controlli di `_check_page` e `require_passive_restore` senza
PyMuPDF (dettaglio §5). Questa è la voce più incerta: non saltarla.
- Criteri: ogni controllo attuale ha equivalente o rifiuto esplicito
  documentato; test negativi per ciascun caso.

### Passo 4 — Dipendenze e packaging (0,5 g)
`pyproject.toml`, lockfile portable, build portable/installer, pacchetto
Linux, demo server, NOTICE (dettaglio §8).
- Criteri: build portable da zero senza PyMuPDF in `site-packages`;
  grep di verifica §10 pulito sugli artefatti.

### Passo 5 — Test, benchmark, doc (0,5–1 g)
Aggiorna test e benchmark (§9), README, LEGGIMI, rimuovi lo spike o
archivialo con nota. Confronto qualità/tempo/dimensione prima/dopo nella
descrizione PR.
- Criteri: suite completa verde dove la wheel Anon Core è disponibile;
  numeri di confronto riportati.

## 5. Controlli di sicurezza da replicare

L'export attuale rifiuta o neutralizza contenuti che potrebbero far
trapelare dati o rendere il risultato non verificabile. Equivalenti:

| Controllo attuale (PyMuPDF) | Stato spike | Strada nella riscrittura |
|---|---|---|
| Rotazione pagina | ✅ rifiuto | mantenere |
| Encryption | ✅ rifiuto | mantenere (pdfminer/pypdfium2 segnalano) |
| Annotazioni (link esclusi) | ✅ rifiuto annotazione testo | enumerare annotazioni via pypdfium2/pikepdf; link scartati perché l'output è ricostruito |
| Immagini grandi | ✅ parziale | definire soglia e comportamento (rifiuto o copertura) come oggi |
| Immagini decorative piccole (logo) | ❌ | oggetti immagine pypdfium2 (bounds) + rimozione/copertura raster; test esistente `test_removes_a_separate_logo...` come specifica |
| `get_texttrace`: testo invisibile/anomalo, glifi senza posizione | ❌ | cross-check: glifi pdfminer vs caratteri pypdfium2 (`FPDFText_*`), render mode anomali, testo fuori pagina/clippato; in dubbio rifiutare |
| Whitelist disegni vettoriali (`get_drawings`) | ❌ | oggetti path pypdfium2: tipi e bounds; testo disegnato come tracciati va rifiutato o coperto; in dubbio rifiutare |
| Form/firme/layer (`is_form_pdf`, `get_sigflags`, `get_ocgs`) | ❌ | parsing catalogo con pikepdf (MPL-2.0, weak copyleft: ok, pubblicare solo modifiche a pikepdf stesso) o pdfminer `PDFDocument.catalog`; rifiutare AcroForm/Sig/OCProperties |
| Chiavi attive catalogo/xref (`require_passive_restore`: A, AA, OpenAction, AcroForm, JavaScript, JS, EmbeddedFiles, EF, AF, RichMediaContent, XFA, Collection, Names) | ❌ | stessa scansione con pikepdf o pdfminer; mantenere messaggi d'errore utente esistenti |
| XObject / contenuti attivi in pagina | ❌ parziale | inventario oggetti pagina pypdfium2; rifiutare tipi non attesi |

Principio: **in dubbio si rifiuta** con `PdfExportError` e messaggio
azionabile (come oggi: "scegli output TXT"), mai esportare un PDF la cui
sicurezza non è verificabile. Ogni controllo nuovo vuole un test negativo
con PDF sintetico costruito ad hoc (ReportLab/pikepdf).

Verifica read-back obbligatoria a fine render (già nello spike): testo
sostituito assente da estrazione **e** dai byte grezzi, segnaposto
presenti, metadati/link originali assenti.

## 6. Decisione aperta: ripristino vettoriale

Oggi `restore.py` preserva grafica vettoriale e pagine non modificate
bit a bit quando ripristina un PDF non prodotto da Persona. Lo spike
rasterizza l'intera pagina a 200 DPI anche in ripristino.

Opzioni:
- **A1. Accettare la rasterizzazione anche in ripristino.** Semplice,
  coerente col modello export, sicurezza massima. Costo: output più
  pesante, grafica vettoriale persa, possibile regressione percepita.
- **A2. Percorso ibrido con pikepdf.** Pagine senza sostituzioni copiate
  intatte; pagine modificate rasterizzate. Preserva gran parte del
  comportamento attuale. Costo: dipendenza MPL in più, complessità,
  superfici di sicurezza da riverificare (oggetti copiati = contenuti
  originali che sopravvivono).
- **A3. Redaction vettoriale vera senza MuPDF.** Non esiste una libreria
  permissiva matura equivalente: scartata.

**Decisione di Gianmarco prima del Passo 2.** Raccomandazione di chi ha
fatto lo spike: A1, salvo che il ripristino vettoriale sia una feature
venduta esplicitamente; A2 solo se serve davvero.

## 7. Qualità: ordine di lettura, colore, performance

- **Ordine di lettura:** lo spike ordina righe per y poi x. Layout
  multi-colonna e tabelle complesse vanno verificati contro la suite
  esistente e i corpora benchmark; se serve, usare l'analisi layout di
  pdfminer (`LAParams`, box) invece dell'ordinamento ingenuo. Criterio:
  nessun peggioramento su benchmark qualità (66 occorrenze, 18 documenti)
  e read-back identico sui casi noti.
- **Colore sostituzione:** da `ncolor` pdfminer (grigio/RGB/CMYK naive).
  Verificare spazi colore esotici (spot, ICC): in dubbio, nero o rifiuto.
- **Performance/dimensione:** target di rientro verso i numeri attuali
  (2,2 s / 2,0 MB su 10 pagine). Leve note, in ordine:
  1. disegnare la sostituzione direttamente sul raster con Pillow e font
     TTF bundlato (Liberation Sans, OFL, ~0,4 MB) → elimina la seconda
     rasterizzazione;
  2. encoding JPEG qualità ~80 per l'immagine pagina invece di PNG;
  3. cache estrazione pdfminer tra inspect e render.
  Misurare con `bench_compare.py` aggiornato prima/dopo ogni leva.

## 8. Dipendenze, artefatti, notice

- `pyproject.toml`: via `PyMuPDF>=1.26.6,<2`; dentro `pypdfium2`,
  `Pillow`, `ReportLab` (runtime). Pin coerenti con la lockfile.
- `scripts/portable-windows.lock`: rigenerare con hash per CPython 3.13
  Windows x64; verificare assenza `pymupdf` e presenza nuove wheel.
- **Portable Windows / installer Inno Setup:** rebuild completo;
  verificare contenuto ZIP (niente `fitz`/`pymupdf` in `site-packages`),
  dimensione finale, avvio e giro PDF su macchina pulita o VM.
- **Pacchetto Linux (Ubuntu 24.04):** nel repo non c'è uno script di
  build equivalente: inventariare cosa contiene `/dl/linux`, aggiornare
  dipendenze (richiede Python 3.12 + venv + pip) e verificare giro PDF.
- **Demo server:** reinstallare lo stack senza PyMuPDF; verificare che
  il processo demo non importi più `pymupdf` (chiude anche il rischio
  §13). Esempi email/XLSX invariati.
- **`THIRD_PARTY_NOTICES`:** file unico generato dall'inventario reale
  dello ZIP, incluso in portable e installer: PDFium (BSD-style),
  librerie native bundlate da Pillow, OpenSSL in cryptography,
  libxml2/libxslt/zlib/libiconv in lxml, Argon2 CC0, CPython PSF,
  Inno Setup. Oggi le notice viaggiano solo nei `dist-info`: fragile.
- **Testi da aggiornare:** README § Licenza, `scripts/portable/LEGGIMI.txt`,
  eventuali copy demo che citano PyMuPDF/AGPL. A migrazione fatta la
  frase diventa: stack interamente permissivo, Anon Core proprietario.

## 9. Matrice di test e comandi

Specifica di comportamento: `tests/test_pdf_export.py` (6 test: geometria
e scarto oggetti originali, pagina visiva senza testo grezzo, blocco
contenuti non verificabili, rifiuto sostituzioni non posizionabili,
rimozione logo, ripristino che preserva grafica/pagine — quest'ultimo
dipende dalla decisione §6).

```bash
# Spike (standalone, niente Anon Core)
pip install pypdfium2 pdfminer.six pillow reportlab pytest
cd spikes/pdf_raster && python -m pytest test_raster_pdf.py -q
python spikes/pdf_raster/bench_compare.py   # richiede anche pymupdf

# Durante la riscrittura
python -m ruff check persona_pdf persona tests
python -m pytest tests/test_pdf_export.py tests/test_documents_text.py \
  tests/test_cli.py tests/test_local_app.py -q

# Suite completa e benchmark (richiedono la wheel Anon Core approvata,
# non disponibile in ogni ambiente: se manca, dichiararlo nella PR)
python -m pytest -q
python benchmarks/run.py --suite quality --check
```

Gate qualità invariato: precisione/recall/F1 100% sui corpora congelati
(66 occorrenze, 18 documenti) o regressione motivata e approvata.

## 10. Definizione di done

- [ ] Nessun `import fitz` / `import pymupdf` / `from pymupdf` nel repo
      (codice, test, benchmark, script) — verifica:
      `grep -rniE "import (fitz|pymupdf)|from (fitz|pymupdf)" --include='*.py' .`
      deve dare zero risultati (record storici in `benchmarks/results/`
      esclusi, sono documenti non codice).
- [ ] `PyMuPDF` assente da `pyproject.toml`, lockfile, `site-packages`
      della portable, pacchetto Linux e stack demo server.
- [ ] Feature PDF standard invariata per l'utente: maschera, ripristino,
      messaggi d'errore azionabili, gate `pdf_output` coerente.
- [ ] Controlli di sicurezza §5 replicati o rifiuti espliciti testati.
- [ ] Suite completa verde con wheel Anon Core; benchmark qualità al
      100% sui corpora congelati; confronto tempo/dimensione riportato.
- [ ] `THIRD_PARTY_NOTICES` in portable e installer; README/LEGGIMI
      aggiornati, nessun riferimento AGPL residuo come stato attuale.
- [ ] Portable Windows e pacchetto Linux rebuildati e verificati;
      download aggiornati; demo ricontrollata online.
- [ ] PR mergiata dopo review di Gianmarco; spike rimosso o archiviato.

## 11. Mitigazione interim (finché PyMuPDF resta distribuito)

Finché la migrazione non è in produzione, il download attuale distribuisce
PyMuPDF AGPL con Anon Core chiuso: posizione non conforme in modo pulito,
rischio pratico basso ma reale, specie con un post pubblico che porta
traffico tecnico sulla demo. Opzioni, in ordine di preferenza:

1. **Accelerare la migrazione** e tenere il download: finestra di
   esposizione di pochi giorni, dichiarata internamente.
2. **Sospendere temporaneamente i download** portable/Linux dalla demo
   (la demo con esempi sintetici resta online) finché la build pulita
   non è pronta.
3. **Portable interim senza feature PDF** (export TXT) finché la
   sostituzione non è pronta: più lavoro di packaging, UX ridotta.
4. **Preventivo Artifex in parallelo** come piano B/ponte: anche solo per
   sapere il prezzo e decidere con dati.

Aggiungere testo AGPL e offerta sorgente **non** sana la parte Anon Core:
non presentarla come mitigazione sufficiente. Decisione di Gianmarco;
chi esegue la migrazione la segnala ma non la prende da solo.

## 12. Rischi

- Regressioni qualità export/ripristino (layer ricercabile, glifi,
  multi-colonna): mitigate da test esistenti come specifica + benchmark.
- Controlli di sicurezza equivalenti incompleti: mitigati dal principio
  "in dubbio si rifiuta" e dai test negativi per caso.
- Performance/dimensione output peggiori: leve §7, misurare prima/dopo.
- Pacchetto Linux non inventariato: potrebbe contenere PyMuPDF anche
  dopo la migrazione Windows se nessuno lo guarda (§8).
- Suite completa non eseguibile senza wheel Anon Core: chi delega deve
  avere la wheel o dichiarare il buco nella PR, come già fatto finora.

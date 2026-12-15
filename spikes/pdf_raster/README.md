# Spike: sostituzione PyMuPDF con stack permissivo

Obiettivo: dimostrare che il giro PDF di Persona (maschera → ripristina) può
fare a meno di PyMuPDF (AGPL) usando solo componenti permissivi, come da
opzione A dell'analisi licenze del 15 dicembre 2026.

> **Per eseguire la migrazione completa leggi
> [MIGRATION.md](MIGRATION.md)**: perché, stato dello spike, mappa del
> codice, piano passo-passo con criteri di accettazione, controlli di
> sicurezza da replicare, decisione aperta sul ripristino vettoriale,
> packaging/notice, matrice di test, definizione di done e mitigazione
> interim del download. Questo README resta il resoconto dello spike.

## Stack

| Ruolo | Libreria | Licenza |
|---|---|---|
| Glifi, posizioni, colore | pdfminer.six (già dipendenza) | MIT |
| Rendering pagina | pypdfium2 (PDFium) | BSD-3-Clause / Apache-2.0 |
| Copertura raster | Pillow | MIT-CMU |
| Ricostruzione PDF + layer invisibile | ReportLab | BSD |

## Design (raster-first, doppia rasterizzazione)

1. pdfminer.six estrae glifi con bbox, origine baseline (`LTChar.matrix`),
   dimensione e colore (`graphicstate.ncolor`).
2. pypdfium2 rasterizza la pagina a 200 DPI.
3. Pillow copre le bbox sensibili con il colore di sfondo campionato sul bordo.
4. ReportLab costruisce una pagina intermedia: immagine coperta + testo
   sostitutivo visibile (Helvetica base14, scalato orizzontalmente per stare
   nella larghezza originale, come l'export attuale).
5. La pagina intermedia viene rasterizzata di nuovo: la sostituzione diventa
   pixel, nessun font TTF da bundlare.
6. ReportLab costruisce la pagina finale: immagine + layer di testo
   invisibile (render mode 3) con le righe modificate.
7. Verifica read-back con pdfminer.six: testo modificato presente, testo
   sostituito assente (anche nei byte grezzi).

Lo stesso motore fa il ripristino: i segnaposto si leggono dal layer
invisibile dell'export mascherato, si copre la riga e si ridisegna il valore.

## Esiti (15 dicembre 2026, ambiente Linux, Python 3.12)

Test standalone in `test_raster_pdf.py` (fuori da `tests/`, niente wheel
Anon Core): **6/6 passati** — maschera su 2 pagine con link e metadati
scartati, ripristino, ripristino con accenti, rifiuto pagina ruotata,
rifiuto annotazione testo, sostituzione senza posizione. Input generati con
ReportLab. Controllo visivo dell'output: pulito, bordi tabella intatti.

Confronto con l'attuale `persona_pdf` PyMuPDF, stesso input sintetico
(10 pagine A4, 2 sostituzioni/pagina, mediana di 5 run, `bench_compare.py`):

| | PyMuPDF attuale | Spike |
|---|---|---|
| Tempo | 2,2 s | 5,1 s |
| Dimensione output | 2,0 MB | 3,1 MB |
| Testo estraibile corretto | sì | sì |

Lo spike è ~2,3× più lento e l'output ~1,5× più grande. Cause: doppia
rasterizzazione (rumore di ricampionamento che peggiora la compressione PNG)
e pdfminer più lento di MuPDF nell'estrazione. Ottimizzazioni note per la
riscrittura: disegnare la sostituzione direttamente sul raster con Pillow e
un font TTF bundlato (Liberation Sans, OFL, ~0,4 MB) elimina la seconda
rasterizzazione; encoding JPEG qualità ~80 per l'immagine pagina.

## Dipendenze: wheel e dimensioni

Wheel verificate per CPython 3.13, Windows x64 e Linux x86_64
(manylinux2014): tutte disponibili.

| Pacchetto | Wheel Windows | Wheel Linux |
|---|---|---|
| pypdfium2 5.15.2 | 4,0 MB | 3,9 MB |
| Pillow 13.0.0 | 7,0 MB | 7,8 MB (12.2.0) |
| ReportLab 5.1.3 | 2,0 MB | 2,0 MB |
| **Totale aggiunto** | **~13 MB** | **~14 MB** |
| PyMuPDF 1.28.2 rimosso | 19 MB | — |

Bilancio netto sulla portable: circa **−6 MB** compressi. pdfminer.six è già
presente. Restano da conservare le notice di PDFium e delle librerie native
bundlate da Pillow (file `THIRD_PARTY_NOTICES`, già previsto dal piano).

## Limiti dello spike / lavoro per la riscrittura completa

- **Controlli di sicurezza parziali.** Implementati: rotazione, encryption,
  annotazioni (link esclusi), immagini grandi. Mancano equivalenti di:
  cross-check texttrace (testo invisibile/anomalo, glifi senza posizione),
  whitelist disegni vettoriali, rimozione immagini decorative piccole,
  form/firme/layer (AcroForm, SigFlags, OCG), chiavi attive nel catalogo.
  Strade: oggetti pagina pypdfium2 (tipi path/image/text, bounds) e parsing
  mirato con pikepdf (MPL-2.0) o pdfminer per catalogo/form/firme.
- **Ordine di lettura**: righe ordinate per y poi x; layout multi-colonna e
  tabelle complesse vanno verificati contro la suite esistente.
- **Ripristino su PDF vettoriali non prodotti da Persona**: lo spike
  rasterizza l'intera pagina (come l'export). L'attuale `restore.py`
  preserva grafica e pagine non modificate bit a bit; con lo stack nuovo
  quel comportamento richiede un percorso separato o va accettata la
  rasterizzazione a 200 DPI anche in ripristino.
- **Colore sostituzione**: da `ncolor` pdfminer (grigio/RGB/CMYK naive);
  spazi colore esotici da verificare.
- **Performance/dimensione**: vedi sopra; da ottimizzare nella riscrittura.
- Suite completa e benchmark non eseguiti qui: manca la wheel Anon Core.
  I test esistenti `tests/test_pdf_export.py` restano la specifica.

## Stima aggiornata

Spike riuscito: nessuna incognita bloccante emersa. Riscrittura completa
`persona_pdf` + controlli sicurezza + lockfile/build portable + test:
**3–5 giornate** (in linea con la stima dell'analisi, 3–6). La voce più
incerta è l'equivalente dei controlli texttrace/drawings e la decisione sul
ripristino vettoriale.

## Come eseguire

```bash
pip install pypdfium2 pdfminer.six pillow reportlab pytest
cd spikes/pdf_raster && python -m pytest test_raster_pdf.py -q
python spikes/pdf_raster/bench_compare.py   # richiede anche pymupdf
```

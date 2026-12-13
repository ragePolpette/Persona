# Qualità del mascheramento e del ripristino — report storico, prima delle correzioni

> **Misura storica pre-correzioni.** I punteggi per categoria sotto il 100% in questa pagina (per esempio AZIENDA, INDIRIZZO e TELEFONO) descrivono lo stato prima del riconoscimento del contesto. I risultati successivi, con tutte le categorie al 100% sui corpora congelati, sono nel [confronto prima e dopo](context-aware-masking.md).

Misura del 13 dicembre 2026 su Linux x86-64, CPython 3.12.16, Anon Core 0.1.0 e PyMuPDF 1.28.2, con il codice di [81f70e1](https://github.com/ragePolpette/Persona/commit/81f70e1ccbb583750c3a568fb37e8b922f997384). Il corpus contiene 13 documenti sintetici con 50 occorrenze sensibili e 28 valori di controllo, più due prove sui limiti dichiarati.

| Categoria | Esatti | Mancati | In più | Precisione | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Totale | 47 | 3 | 10 | 82.5% | 94.0% | 87.8% |
| ALTRO | 1 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| AZIENDA | 3 | 2 | 7 | 30.0% | 60.0% | 40.0% |
| CF | 1 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| EMAIL | 12 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| IBAN | 3 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| INDIRIZZO | 5 | 0 | 2 | 71.4% | 100.0% | 83.3% |
| PERSONA | 12 | 1 | 0 | 100.0% | 92.3% | 96.0% |
| PIVA | 3 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| TELEFONO | 6 | 0 | 1 | 85.7% | 100.0% | 92.3% |
| URL | 1 | 0 | 0 | 100.0% | 100.0% | 100.0% |

- 13/13 file mascherati.
- 1/50 occorrenze sensibili ancora integre.
- 3/50 occorrenze prive di sostituzione integrale del tipo atteso.
- 27/28 valori di controllo conservati.
- 69/76 etichette dei campi conservate.
- 13/13 file con testo ripristinato come atteso.
- Prova `scansione-pdf` superata.
- Prova `identificativo-numerico-excel` superata.

Due ragioni sociali sono state mascherate solo in parte. Un nome internazionale accentato è rimasto intero. Tra i falsi positivi ci sono un codice di lotto preso per un telefono e alcune etichette dei campi Excel. Il ripristino ha ricostruito il testo atteso per tutti i casi, compresa la nota aggiunta ai PDF dopo la mascheratura.

I punteggi valgono per il corpus pubblicato. Il confronto del testo e dei campi non misura la fedeltà grafica o la copertura di metadati, immagini e oggetti non annotati. [Metodo e istruzioni](../README.md) · [Esiti per documento, hash del corpus e versioni](quality-linux-x86_64.json)

# Confronto del mascheramento prima e dopo

Confronto su Linux x86-64 dopo le modifiche a Persona e alle regole deterministiche di Anon Core.
Il secondo corpus è stato annotato e misurato prima di modificare il rilevamento.

| Corpus | Rilevati esattamente | Precisione | Recall | Etichette preservate |
| --- | ---: | ---: | ---: | ---: |
| Iniziale | 47/50 → 50/50 | 82,5% → 100,0% | 94,0% → 100,0% | 69/76 → 76/76 |
| Secondo | 11/16 → 16/16 | 47,8% → 100,0% | 68,8% → 100,0% | 23/28 → 28/28 |

Nei due corpora, tutti i valori attesi sono stati mascherati integralmente e tutti i 18 documenti
sono stati ripristinati come atteso. Le prove sul PDF scansito e sull'identificativo numerico in Excel
continuano a produrre il rifiuto e l'avviso previsti. I punteggi descrivono questi esempi sintetici.

## Risultati per categoria dopo le correzioni

Corpus iniziale:

| Categoria | Esatti | Mancati | In più | Precisione | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Totale | 50 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| ALTRO | 1 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| AZIENDA | 5 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| CF | 1 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| EMAIL | 12 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| IBAN | 3 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| INDIRIZZO | 5 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| PERSONA | 13 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| PIVA | 3 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| TELEFONO | 6 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| URL | 1 | 0 | 0 | 100.0% | 100.0% | 100.0% |

Secondo corpus:

| Categoria | Esatti | Mancati | In più | Precisione | Recall | F1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Totale | 16 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| AZIENDA | 4 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| EMAIL | 5 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| PERSONA | 4 | 0 | 0 | 100.0% | 100.0% | 100.0% |
| TELEFONO | 3 | 0 | 0 | 100.0% | 100.0% | 100.0% |

Le tabelle derivano dai dati grezzi in [context-aware-masking.json](context-aware-masking.json), sezione `quality_after`.

## Latenza del giro completo

Due esecuzioni consecutive sulla stessa macchina cloud, con 20 misure per file dopo 2 giri
di riscaldamento. I tempi includono revisione, mascheramento, verifica del file scritto e ripristino.

| Documento | p50 prima | p50 dopo | p95 prima | p95 dopo |
| --- | ---: | ---: | ---: | ---: |
| contatti.xlsx | 1643 ms | 1642 ms | 2771 ms | 2683 ms |
| preventivo-01.pdf | 2447 ms | 2592 ms | 3758 ms | 3638 ms |

[Metodo e comandi](../README.md) · [Dati grezzi, configurazione e hash](context-aware-masking.json)

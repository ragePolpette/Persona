# Changelog

## Unreleased

- L'export e il ripristino PDF non usano più PyMuPDF (AGPL): lo stack è interamente permissivo (pdfminer.six, PDFium tramite pypdfium2, Pillow, ReportLab). Stessa API, stessi messaggi; controlli di sicurezza replicati con un test negativo per ciascuno, più un confronto carattere per carattere tra due letture indipendenti della pagina.
- Il ripristino PDF copia intatte le pagine senza segnaposto e ricostruisce come immagine solo quelle modificate.
- Le build portable includono `THIRD_PARTY_NOTICES.txt`, generato dalle dipendenze effettivamente installate; la build fallisce se PyMuPDF è presente.
- Persona usa un motore compilato separato per mascheramento, verifica e ripristino.
- La portable Windows include il runtime e richiede una wheel del motore approvata come input per la build.
- Interfaccia, CLI, formati documentali e compatibilità dei vault conservano il comportamento della versione di partenza.
- Il README collega il confronto di qualità dopo il riconoscimento del contesto (100% di precisione e recall sui corpora congelati) e mostra uno screenshot dell'interfaccia con dati sintetici.
- Il benchmark di qualità ha un gate esplicito `--check` e un manifest di compatibilità per la build di Anon Core; aggiunto un nuovo holdout annotato, non ancora misurato.
- L'esportazione PDF impaginato è una funzionalità standard: PDF di default nell'interfaccia e nella CLI (`--txt-output` per il testo), dipendenze incluse e portable senza attivazione.

# Changelog

## Unreleased

- Persona usa un motore compilato separato per mascheramento, verifica e ripristino.
- La portable Windows include il runtime e richiede una wheel del motore approvata come input per la build.
- Interfaccia, CLI, formati documentali e compatibilità dei vault conservano il comportamento della versione di partenza.
- Il README collega il confronto di qualità dopo il riconoscimento del contesto (100% di precisione e recall sui corpora congelati) e mostra uno screenshot dell'interfaccia con dati sintetici.
- Il benchmark di qualità ha un gate esplicito `--check` e un manifest di compatibilità per la build di Anon Core; aggiunto un nuovo holdout annotato, non ancora misurato.
- L'esportazione PDF impaginato è una funzionalità standard: PDF di default nell'interfaccia e nella CLI (`--txt-output` per il testo), dipendenze incluse e portable senza attivazione.

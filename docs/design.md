# Architettura di Persona

- `persona.desktop` serve la UI sul loopback con una sessione locale. `persona.cli` espone i comandi da terminale. Entrambe usano `persona.workflows`.
- `persona.documents` e gli adapter Office espongono i documenti come segmenti di testo e applicano le modifiche restituite dal motore.
- Anon Core analizza i segmenti, sostituisce e verifica i valori, riconosce i segnaposto nelle risposte e prepara il ripristino. Accede a glossario e mappature tramite il contratto strutturale `MappingStore`.
- `persona.vault` apre i formati precedenti e salva nel formato 3. Registra le associazioni e il riferimento all'export prima di consegnare l'output, usa un lock per le scritture e verifica il file di revisione `.head`. La chiave viene derivata dalla password in memoria per l'operazione.

Una build desktop apre il browser su un indirizzo locale assegnato all'avvio. File originali e risultati intermedi restano nella directory temporanea locale durante l'elaborazione. Il browser riceve il risultato dopo i controlli previsti dal flusso.

Componenti Office come immagini, grafici e collegamenti possono richiedere verifica manuale. Un PDF con testo estraibile produce un PDF impaginato ricercabile (o un TXT su richiesta), senza OCR.

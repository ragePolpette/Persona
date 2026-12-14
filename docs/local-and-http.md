# Persona locale e futura API HTTP

## Avvio e build

Da una copia del repository con Python 3.11 o successivo e pip:

```sh
python scripts/build_mockup.py
python scripts/build_portable.py --core-wheel path/to/persona_anon_core-0.1.0-cp313-cp313-win_amd64.whl
```

Gli output sono `dist/Persona-mockup.html` e `dist/Persona-Windows-x64.zip`. La build richiede la wheel compilata approvata del motore, scarica il runtime ufficiale Windows x64 e le wheel bloccate in `scripts/portable-windows.lock`. Con una cache che contiene lo ZIP del runtime e una cartella di wheel, passa `--cache <cartella> --wheelhouse <cartella>` per assemblare il pacchetto offline.

Su Windows estrai tutto e apri `Avvia Persona.cmd`. Il browser predefinito apre la UI su un indirizzo loopback con una porta assegnata all'avvio. **Blocca e chiudi** revoca la sessione e ferma il processo. L'inattività porta allo stesso blocco dopo cinque minuti. La cartella dei vault coincide con quella della CLI, sotto `~/.persona/projects` o `PERSONA_HOME/projects`. I documenti di prova sono in `Esempi`. Per avviare la UI dal sorgente, installa la wheel approvata del motore per il tuo sistema e Persona con le dipendenze standard, poi lancia `python -m persona.desktop`.

## Confini del backend

- `persona.workflows` riceve un documento e un vault aperto. Riusa i rilevatori, le modifiche, i controlli sul risultato scritto e il ripristino del motore. La CLI e l'app locale chiamano gli stessi flussi.
- `persona.local_app` valida le richieste, risolve il progetto, apre e salva il vault, gestisce le directory temporanee e adatta i risultati. Il ripristino richiede una copia mascherata registrata e limita i segnaposto a quell'export. L'UI riusa l'ultima copia mascherata nella scheda per lo stesso progetto o accetta il file esatto scaricato da Persona.
- `persona.desktop` espone l'app locale al browser. Il frontend usa un trasporto che può essere sostituito. Il mockup lo sostituisce con una simulazione senza richieste di rete.

## Esposizione remota

1. Aggiungi un adapter HTTP dietro HTTPS con operazioni per analisi, conferma mascheramento e ripristino. Sostituisci il trasporto JS; riusa `persona.workflows`. Il server desktop e il suo token sono pensati per loopback.
2. Autentica la richiesta prima di caricare progetti o contenuti. Risolvi ogni ID di progetto attraverso la coppia cliente-progetto verificata lato server. Usa uno spazio di lavoro privato per richiesta e storage, chiavi e backup isolati per cliente.
3. Mantieni analisi e conferma legate al contenuto e alla stessa identità. Il commit del vault deve precedere la consegna del documento. Coordina le scritture attraverso transazioni o lock per progetto condivisi tra i worker.
4. Applica limiti al caricamento e ai documenti espansi, separa il parsing in worker con quote di risorse, e definisci la cancellazione dei temporanei e dei backup. I log devono omettere documenti, valori rilevati e password.

# Export e ripristino PDF

Mascherando un PDF, il formato di uscita predefinito è **PDF impaginato**, sia nell'interfaccia sia nella CLI. Per ottenere un TXT scegli TXT dal menu dell'interfaccia o usa `--txt-output` nella CLI (anche `--stdout` e `--force` producono testo).

```sh
persona anonymize documento.pdf -p progetto
persona anonymize documento.pdf -p progetto --txt-output
```

## Come viene generato

Persona mantiene dimensioni e aspetto delle pagine:

1. legge ogni carattere con la sua posizione (pdfminer.six) e lo confronta con una seconda lettura indipendente (PDFium): se le due letture non coincidono, l'export si ferma;
2. disegna la pagina a 200 dpi;
3. sostituisce i pixel dei caratteri da mascherare con quelli della stessa pagina disegnata senza testo, così linee, riquadri e sfondi delle tabelle restano intatti;
4. disegna i segnaposto al posto dei valori;
5. crea un nuovo PDF con l'immagine della pagina e un livello di testo invisibile e ricercabile;
6. rilegge il PDF prodotto e controlla che il testo sia esattamente quello atteso.

Del file originale arrivano nel risultato solo i pixel: link, metadati, allegati, font e contenuti interattivi vengono scartati.

## Limiti

L'export è pensato per PDF nativi con testo orizzontale, anche con tabelle semplici. Le piccole immagini separate dal testo, come i loghi, vengono rimosse.

Persona blocca l'output PDF quando non può verificare che tutto il testo visibile sia stato letto: scansioni, immagini grandi o sovrapposte al testo, testo invisibile, trasparente o solo contornato, grafica che non sia fatta di linee e rettangoli, sfumature e motivi, grafica annidata, annotazioni, moduli, firme, livelli, pagine ruotate, PDF cifrati o danneggiati. Blocca anche le sostituzioni che non entrano nello spazio disponibile e i caratteri che il font standard dei PDF non sa scrivere (fuori dall'alfabeto latino dell'Europa occidentale). In questi casi puoi esportare in TXT, se il testo è estraibile.

## Ripristino

Carica il PDF mascherato, o la risposta in PDF, nello stesso progetto: Persona sostituisce i segnaposto e restituisce un PDF.

- Le pagine senza segnaposto vengono copiate così come sono, con la loro grafica vettoriale.
- Le pagine con segnaposto vengono ricostruite come immagine a 200 dpi con testo ricercabile, come nell'export. Se la pagina è un export di Persona, Persona ridipinge le righe interessate con il colore di sfondo.

Il ripristino richiede testo selezionabile. Il documento ripristinato non conserva i metadati del PDF caricato. Persona rifiuta i PDF cifrati, firmati o con azioni, moduli o allegati: salva prima una copia passiva.

## Dipendenze

Il supporto PDF è incluso nelle dipendenze standard e nelle versioni scaricabili, senza attivazione né download. L'elaborazione è offline. Tutti i componenti hanno licenze permissive: pdfminer.six (MIT), PDFium tramite pypdfium2 (BSD-3-Clause / Apache-2.0), Pillow (MIT-CMU) e ReportLab (BSD). Le versioni scaricabili includono `THIRD_PARTY_NOTICES.txt` con i testi completi di tutte le licenze, comprese quelle delle librerie native incluse nelle wheel.

Fino alla versione 0.2.x l'export PDF usava PyMuPDF, disponibile solo con licenza AGPL o commerciale: l'AGPL avrebbe richiesto di pubblicare anche il sorgente di Anon Core, quindi è stato sostituito.

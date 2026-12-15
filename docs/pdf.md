# Export e ripristino PDF

Mascherando un PDF, il formato di uscita predefinito è **PDF impaginato**, sia nell'interfaccia sia nella CLI. Per ottenere un TXT scegli TXT dal menu dell'interfaccia o usa `--txt-output` nella CLI (anche `--stdout` e `--force` producono testo).

```sh
persona anonymize documento.pdf -p progetto
persona anonymize documento.pdf -p progetto --txt-output
```

## Come viene generato

Persona mantiene dimensioni e aspetto delle pagine: rimuove i caratteri selezionati, disegna i segnaposto al loro posto e crea un nuovo PDF con pagine raster a 200 dpi e testo selezionabile. Link, metadati e allegati del file originale vengono scartati.

## Limiti

L'export è pensato per PDF nativi con testo orizzontale, anche con tabelle semplici. Le piccole immagini separate dal testo, come i loghi, vengono rimosse.

Persona blocca l'output PDF per scansioni, immagini grandi o sovrapposte al testo, moduli, firme, annotazioni e sostituzioni che non entrano nello spazio disponibile. In questi casi puoi esportare in TXT, se il testo è estraibile.

## Ripristino

Carica il PDF mascherato, o la risposta in PDF, nello stesso progetto: Persona sostituisce i segnaposto e restituisce un PDF. Se il PDF è un export raster di Persona, ridisegna le righe interessate. Il ripristino richiede testo selezionabile.

## Dipendenze

Il supporto PDF è incluso nelle dipendenze standard e nelle versioni scaricabili, senza attivazione né download. L'elaborazione è offline. PyMuPDF è disponibile con [licenza AGPL o commerciale](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright).

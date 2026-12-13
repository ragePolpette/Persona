# Risultati su Linux x86-64

Misura del 12 dicembre 2026 in un ambiente Linux cloud su AMD EPYC 9V74, con 9 CPU logiche visibili, CPython 3.12.16 e PyMuPDF 1.28.2. I file temporanei erano su tmpfs. Persona eseguiva il codice di [81f70e1](https://github.com/ragePolpette/Persona/commit/81f70e1ccbb583750c3a568fb37e8b922f997384) e il motore compilato Anon Core 0.1.0.

Ogni caso include 20 giri misurati dopo 2 giri di riscaldamento. Le celle mostrano **p50 / p95 in millisecondi**. Il totale include revisione, mascheramento e ripristino con confronto rispetto al file condiviso.

| File | Dimensione | Byte | Email | Revisione | Mascheramento | Ripristino | Totale |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| contatti.txt | 20 righe | 1120 | 20 | 50.51 / 61.49 | 52.76 / 60.78 | 49.43 / 56.80 | 153.44 / 172.14 |
| condizioni.docx | 30 paragrafi + titolo | 36771 | 30 | 53.54 / 76.76 | 63.07 / 65.47 | 58.18 / 79.99 | 175.10 / 201.01 |
| contatti.xlsx | 200 righe + intestazione | 8204 | 200 | 79.39 / 86.00 | 114.21 / 135.67 | 64.18 / 69.70 | 261.96 / 288.66 |
| preventivo-01.pdf | 1 pag. | 3708 | 8 | 70.63 / 87.13 | 347.29 / 397.05 | 334.30 / 372.51 | 756.40 / 822.28 |
| preventivo-08.pdf | 8 pag. | 27094 | 64 | 106.71 / 140.72 | 2272.31 / 2375.83 | 1885.38 / 2017.64 | 4292.07 / 4375.36 |

Il giro completo ha un p95 di **822 ms** sul PDF da una pagina e di **4,38 s** su quello da otto pagine. Sul PDF da una pagina, il p95 è **397 ms** per il mascheramento e **373 ms** per il ripristino con la nota aggiunta dopo la mascheratura. Sui tre documenti TXT, DOCX e XLSX, il giro completo ha un p95 tra **172 e 289 ms**.

Questi tempi descrivono i documenti del corpus e la macchina indicata. [Metodo e istruzioni](../README.md) · [Dati grezzi, hash degli input e versioni](linux-x86_64.json)

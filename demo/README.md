# Demo pubblica di Persona

La pagina mostra un preventivo in un'email e un foglio Excel di contatti fittizi. Il visitatore sceglie un documento, rivede i rilevamenti, scarica il risultato mascherato e prova il ripristino di una risposta simulata. I documenti e la risposta vengono forniti dal servizio. Le richieste contengono solo l'identificativo dell'esempio, la revisione e le scelte sui valori da lasciare visibili.

L'API elabora gli esempi con il motore compilato. Per il ripristino ricostruisce il risultato mascherato con le stesse scelte e una mappa in memoria. Questa mappa ha la durata della richiesta. Il server demo è separato dal server della portable.

## Anteprima locale

Da un ambiente che ha già installato la wheel privata di Anon Core per il sistema in uso:

```sh
python -m pip install . -r demo/requirements.txt
python -m demo.build --api-origin http://127.0.0.1:8081
PERSONA_DEMO_ORIGIN=http://127.0.0.1:8080 python -m demo.server
```

In un secondo terminale:

```sh
python -m http.server 8080 --bind 127.0.0.1 --directory dist/web-demo
```

Apri [la demo locale](http://127.0.0.1:8080).

## Pubblicazione

1. Installa Persona, `demo/requirements.txt` e la wheel di Anon Core per il server. Installa la wheel dal canale privato e distribuiscila insieme al servizio.
2. Avvia il servizio dietro un reverse proxy HTTPS, limitando la frequenza delle richieste. Configura `PERSONA_DEMO_ORIGIN` con l'origine esatta di Pages, ad esempio `https://ragepolpette.github.io`. L'indirizzo della pagina può includere `/Persona/`, l'origine no.

   ```sh
   PERSONA_DEMO_ORIGIN=https://ragepolpette.github.io \
     gunicorn --bind 127.0.0.1:8081 --workers 2 'demo.server:create_app()'
   ```

3. In **Settings → Pages**, seleziona **GitHub Actions**. Avvia manualmente **Publish Persona web demo** da `main`, inserendo l'origine HTTPS dell'API. Il campo `windows_url` collega lo ZIP Windows quando c'è un download pubblico.
4. Controlla la pagina pubblicata e completa il giro mascheramento/ripristino con entrambi gli esempi. Condividi il link della pagina dopo il controllo. Per chiudere la prova a fine campagna, rimuovi il deploy di Pages e spegni il servizio demo.

La build di Pages contiene HTML, CSS, JS e l'icona. Il servizio usa la wheel privata sul server. L'API permette solo gli esempi fissi e non accetta testo libero, file o richieste relative a vault.

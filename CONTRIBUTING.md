# Contribuire a Persona

Le verifiche pubbliche eseguono il lint e generano il mockup senza dipendenze private. Prima di proporre modifiche alla UI, usa dati sintetici.

Per eseguire i test di integrazione, installa la wheel approvata del motore per il tuo sistema e la tua versione di Python:

```sh
python -m pip install --no-index --no-deps path/to/compiled-core.whl
python -m pip install -e ".[dev]"
python -m ruff check .
python -m pytest -q
```

Il workflow Windows privato compila la wheel, verifica il core e l'app, produce il pacchetto e collauda lo ZIP estratto. Non inserire sorgenti del motore, credenziali, vault reali o archivi diagnostici nel repository pubblico.

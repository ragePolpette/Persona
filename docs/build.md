# Build

Tutte le build richiedono la wheel approvata di Anon Core per la piattaforma di destinazione.

## Portable Windows

Si può costruire da Linux, macOS o Windows usando la wheel di Anon Core per CPython 3.13 Windows x64. Il risultato è `dist/Persona-Windows-x64.zip`.

```sh
python scripts/build_portable.py --core-wheel path/to/persona_anon_core-0.1.0-cp313-cp313-win_amd64.whl
```

## Setup Windows

`Persona-Setup-Windows-x64.exe` installa Persona per l'utente corrente e aggiunge **Invia a → Persona per AI** in Esplora file (su Windows 11 è sotto **Mostra altre opzioni**). Selezioni un file, indichi un progetto esistente e inserisci la password: Persona salva la copia verificata in `%LOCALAPPDATA%\Persona\AI` e ne copia il percorso negli appunti. Conserva quella copia per il ripristino. La disinstallazione rimuove il collegamento.

Il setup si compila su Windows con Inno Setup 6.3 o successivo e la stessa wheel della portable:

```powershell
python scripts/build_installer.py --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" --core-wheel path/to/persona_anon_core-0.1.0-cp313-cp313-win_amd64.whl
```

## Wheel Linux

Il workflow **Linux wheel** compila e verifica la wheel di Persona su Ubuntu 24.04 x86-64 con Python 3.12 e la pubblica come artefatto `Persona-Linux-x64` nelle Actions.

## Mockup dell'interfaccia

```sh
python scripts/build_mockup.py
```

Usa solo il codice di questo repository.

from ctypes import windll

try:
    from persona.desktop import main

    main()
except Exception:
    windll.user32.MessageBoxW(
        None,
        "Persona non si è avviata. Estrai l'intero ZIP e controlla che sia configurato un browser predefinito.",
        "Persona",
        0x10,
    )

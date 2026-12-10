# Security Policy

## Scope

Persona is a local command-line tool. It masks sensitive values in documents before they are shared with an external service (typically an AI), and restores them afterwards. In scope:

- The encrypted vault (`persona/vault.py`): AES-256-GCM with an Argon2id derived key, the envelope header authenticated as associated data, bounded KDF parameters, rotating encrypted backups.
- The anonymization pipeline, including the safety check that re-reads the written file.
- DOCX and XLSX handling, including removal of author and revision metadata and hardened XML parsing (no entity expansion, no DTDs, no network access).
- The restore step.

## Threat model

Persona assumes the machine running it is trusted and the external service is not. The goal is that the file you share does not contain the values stored in the vault or values the detectors recognise.

What Persona does:

- Keeps the placeholder-to-value mapping only in the vault, encrypted with a password-derived key.
- Re-opens the staged output and checks the content it supports. The CLI blocks detected sensitive values or gaps in coverage unless you explicitly use `--force`. The desktop app blocks detected leaks and displays coverage warnings.
- Limits restore to the supplied document's placeholders when you use `restore --sent`. Keep that document locally and use it for the matching response.
- Rejects vault writes if another session updated the vault after it was opened.
- Scrubs author, last-modified-by, company and revision/comment author fields, and the page thumbnail, in DOCX/XLSX output.

What Persona does not protect against:

- Sensitive values that no detector or glossary entry matches. Detection is heuristic. Review the output before sending real data.
- Text inside images, charts, SmartArt, pivot tables, drawings, external links, data connections and macros. Detected unsupported content produces a coverage warning in the desktop app and exit code 4 in the CLI.
- Identifiers stored as numbers in spreadsheets.
- Identification from context (for example "the only supplier of X in Y").
- A compromised local machine, a weak vault password, or a password exposed through the `PERSONA_PASSWORD` / `PERSONA_NEW_PASSWORD` environment variables.
- Copies of the vault made outside Persona. Persona's own `.bak` files are encrypted like the vault and are deleted by `persona rekey`, but a copy you made yourself keeps opening with the old password.
- The behaviour of the service that receives the anonymized file.

## Reporting a vulnerability

Please report privately through GitHub Security Advisories: open the repository's Security tab and choose "Report a vulnerability". If that is not available, open a minimal issue asking for a private contact channel, without technical details or sample data.

Do not include real personal data in reports. Use synthetic examples.

Useful reports include a leak that the safety check misses, a flaw in the vault format or key handling, and a restore behaviour that returns the wrong value.

## Not covered

- Missed detections of ordinary sensitive values in unusual formats. These are accuracy issues; open a normal issue with a synthetic example.
- Issues that require an already compromised machine or access to the unlocked vault.
- Vulnerabilities in third-party dependencies that have no demonstrated effect on Persona.

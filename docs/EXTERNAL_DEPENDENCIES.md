# External Dependencies and Decisions

## Needed for local verification

- Docker Desktop Linux engine to be running.
- Python 3.12 environment with `backend/requirements.txt` installed (current available Python 3.15 has no pytest).
- PostgreSQL for migration and runtime checks; no database state was inspected during the audit.

## Needed before a controlled pilot

- Identity provider or an approved authentication implementation and business user lifecycle.
- Business policy for consent language/source, opt-out, allowed contact windows, retention, escalation, and transcript access.
- Selected telephony vendor, account, credentials, eligible caller ID, public HTTPS webhook, verified regional availability and prices.
- Selected AI/STT/TTS services, credentials, Telugu/Telugu-English capability validation, privacy terms, and usage limits.
- Hosting/domain/HTTPS, secret management, monitoring/alerting, and encrypted backup/restore plan.
- Qualified review of applicable telecom, privacy, consent, recording, and retention requirements.

No provider has been selected, no credentials are present in this document, and no real calls have been made.

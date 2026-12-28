# Deployment and Operations

Public deployment is not prepared or authorized. The Compose file is for local development: it uses development database credentials, publishes PostgreSQL and Redis ports, has no HTTPS, and does not include authentication or production secret management.

Before deployment, choose a hosting environment and managed PostgreSQL/Redis as needed; provide HTTPS and a domain; store secrets in the host's secret manager; restrict network ingress; configure backups and restore drills; apply Alembic migrations as a reviewed release step; configure monitoring, alerting, retention, and log access; and verify health/readiness and graceful shutdown. Do not expose `/docs` or development services publicly by default.

## Database operations

Current local migration command: `alembic upgrade head` from `backend`; the backend container also runs this command automatically at startup. That startup behavior needs to be changed to a reviewed release migration step before production use. Review migration SQL and take a verified backup before any production-like migration. No downgrade or destructive reset procedure is authorized by this document. Backups must be encrypted and restore-tested in an isolated environment; actual backup storage and retention are hosting decisions still required.

## Pilot gate

Authentication and tenant authorization, consent/opt-out, real provider callback verification, rate limiting, safe logs, monitoring, backup/restore, privacy/retention decisions, HTTPS, and a rollback plan must be completed and tested before a controlled pilot. Verify telecom, privacy, consent, recording, and data-retention duties with qualified advisers; this document does not claim legal compliance.

# Test Plan

## Current checks

- Frontend: `npm test -- --run`, `npm run build`.
- Backend: from `backend`, `python -m pytest -q` using an isolated test database configured by `tests/conftest.py`.
- Docker: `docker compose config`, `docker compose up --build`, health endpoint, and Alembic upgrade against a disposable local database. Never reset or delete the pilot database/volume.

On 2026-10-23 frontend tests passed (1 test) and production build passed. Backend tests did not run: pytest is not installed in the available Python 3.15. Docker runtime could not be queried because Docker Desktop was unavailable.

## Required coverage before pilot

- Profile read/update and persistence; bootstrap marker reuse, ambiguity, and matching duplicates.
- Tenant isolation and unauthorized access across every API route.
- Agent/workflow validation, ownership, disabled workflow behavior, and configuration failures.
- Event payload/name/phone validation, consent/opt-out, idempotency (including concurrent submissions), and duplicate event responses.
- Customer creation/update, mock call completion, duplicate call prevention, provider error/timeout, retry state, and transaction rollback.
- Duplicate, invalid-signature, and cross-tenant callbacks once callbacks exist.
- Frontend settings, workflow create/edit, agent selection, call detail, failure states, and critical event flow.
- Migration upgrade from a copy of a representative existing schema; never test by resetting real business data.

Automated tests must never initiate real calls or incur paid provider usage.

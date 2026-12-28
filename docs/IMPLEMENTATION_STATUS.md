# Implementation Status

Updated: 2026-10-23. No database records were changed during the audit.

| Area | Status | Evidence / limitation |
|---|---|---|
| Health and database connectivity | Implemented but not fully verified | `/health` checks `SELECT 1`; Docker/database unavailable in this session. |
| Demo bootstrap reuse | Implemented but not fully verified | Marker and ambiguity checks exist; requires backend tests against a database. |
| Business profile GET/PATCH | Implemented but not fully verified | Route and UI exist; API persistence not exercised here. |
| Agents | Implemented but not fully verified | List API exists; agent CRUD/config UI is incomplete. |
| Workflows | Implemented but not fully verified | List/create/enable API and UI exist; editing and full tests unavailable. |
| Lead/appointment events | Implemented but not fully verified | Generic event API and demo lead endpoint exist; appointment endpoint/CRUD absent. |
| Event idempotency | Implemented but not fully verified | Unique business/key constraint and duplicate lookup exist; concurrency tests unavailable. |
| Outbound call execution | Mock only | Synchronous mock provider fabricates completed call data. |
| Real telephony | Not implemented | No provider selected; callbacks and signature validation absent. |
| AI conversation | Mock only | Introductory text builder only; no AI/audio services. |
| Consent/opt-out | Not implemented | Must precede real calling. |
| Authentication and tenant authorization | Not implemented | Current demo business dependency is not an auth boundary. |
| Frontend test/build | Implemented and tested | 1 Vitest test passed; production build passed. |
| Backend test suite | Implemented but not fully verified | Could not run; pytest unavailable in current environment. |
| Docker runtime | Implemented but not fully verified | Compose file exists; Docker engine unavailable. |

## Tests actually run

- `npm test -- --run` (frontend): passed, 1 test.
- `npm run build` (frontend): passed.
- `pytest -q` (backend): not run; command unavailable.
- `py -m pytest -q` (backend): failed because pytest is not installed in available Python 3.15.
- `docker compose ps`: unable to connect to Docker Desktop Linux engine.

## Files changed

- `docs/MVP_AUDIT.md` — observed state, risks, environment results, dependencies, priorities.
- `docs/IMPLEMENTATION_STATUS.md` — accurate feature statuses and executed checks.
- `docs/LOCAL_SETUP.md`, `docs/TELEPHONY_INTEGRATION.md`, `docs/AI_VOICE_INTEGRATION.md`, `docs/TEST_PLAN.md`, `docs/DEPLOYMENT.md`, and `docs/EXTERNAL_DEPENDENCIES.md` — setup and remaining external work.

## Blockers and next action

Backend verification and runtime inspection are blocked by the missing Python test environment and stopped Docker engine. Start Docker Desktop and provide/use the project's supported Python environment (3.12+) to run the backend suite and safely inspect migration/database state. Authentication and consent policy choices are required before a controlled pilot can be exposed or call real customers.

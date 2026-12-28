# MVP Audit

Audit date: 2026-10-23. This is a code and configuration review of the checked-out workspace. No database records were modified. The workspace has no `.git` directory, so Git status and history could not be inspected.

## What works in the checked-out code

- FastAPI exposes `/health` plus business profile, agents, workflows, events, and calls routes under `/api/v1`.
- The SQLAlchemy models and two Alembic revisions define businesses, users, agents, customers, workflows, events, calls, call events, audit logs, and subscriptions.
- The demo bootstrap checks a stable JSON marker and refuses ambiguous marked businesses; a separate adoption command exists. Bootstrap can create a demo tenant if no candidate exists.
- Event ingestion validates Pydantic field lengths, checks an idempotency key per business, stores events, selects the first enabled matching workflow, upserts customers, and synchronously invokes an immediate outbound workflow.
- The telephony implementation is explicitly a mock. It returns fabricated transcript/outcome data, and the call service records it as `mock`.
- The React dashboard includes overview, business settings, workflows, appointments, and recent calls. It calls the local API and has some loading/error/success handling.
- Frontend Vitest: 1 test passed. Frontend production build passed (Vite 6.0.7).

## Mock only

- Outbound calling and all call results are simulated by `MockTelephonyProvider`; there is no real provider adapter or callback endpoint.
- Conversation handling builds an introductory string only. It does not run speech recognition, language models, speech synthesis, interruptions, or live Telugu conversations.
- Redis is configured as a Compose service but is not used by the workflow path; event handling and mock calling are synchronous.

## Incomplete or broken

- README is stale: it says only `/health` is active, although domain routes are registered and the UI includes workflow operations.
- Backend automated tests could not run in this environment: `pytest` is not on PATH and Python 3.15 has no pytest installed. No project virtual environment was present.
- Docker Compose runtime could not be inspected: Docker Desktop's Linux engine named pipe was unavailable.
- No Git metadata exists in this workspace, so changed/uncommitted work and repository history are unknown.
- The browser UI lacks complete CRUD for agents, workflows (only create and enable toggle), leads/customers, appointment management, and a manual-call request. The inspected API likewise lacks several of these endpoints.
- There is no background queue, scheduled workflow execution, retry worker, status callback processing, or provider webhook.
- Call creation does not check agent activity, consent, opt-out state, business caller-id configuration, or number validity. Provider exceptions are not converted into a durable failed call/event state. The current mock call returns COMPLETED synchronously.
- Event signatures are optional in local mode. The dashboard business resolver trusts a singleton bootstrap business and there is no authentication/authorization; protected tenant operations are therefore not safe for exposure.
- Workflow agent assignment checks tenant ownership on create but does not require the agent to be active. Workflow update is limited to enabled state.
- Bootstrap lookup relies on JSON extraction behavior and the available migrations/runtime database have not been verified. Startup does not automatically run migrations, which is generally safer, but setup instructions need to state that explicitly.
- `DATABASE_URL` defaults to a local SQLite file in settings while Compose supplies PostgreSQL; `.env` is loaded both by Compose and Pydantic. Production secret strength and configuration are not validated at startup.
- The demo lead endpoint derives its event identifier from phone/date/time, which can collapse separate same-day requests into one event. Generic event idempotency hashes customer/payload, which is deterministic but not an explicit business submission identity.
- Error handling and logs are minimal. Database health check catches exceptions but emits only a generic health response. No readiness split, structured request correlation, rate limiting, backup/restore, or monitoring is set up.

## Security and reliability risks

1. **Critical before any network exposure:** no authentication and no real tenant authorization. Current singleton tenant lookup is not an access control boundary.
2. **Critical before any outbound contact:** no consent/opt-out model or enforcement. Mock calls are safe simulations, but this path cannot be enabled for real calling as-is.
3. **High:** event HMAC uses one shared static secret and is bypassed when signature is absent in local/test; there is no replay window or per-business key management.
4. **High:** external provider errors can interrupt a transaction after a call record flush and do not produce a durable retry/failure workflow.
5. **High:** no durable queue/idempotent call uniqueness guard exists beyond one event idempotency key; concurrent retries and provider status events are not supported.
6. **Medium:** PII (phone numbers, names, transcripts) is stored in ordinary database fields without retention, access audit, or encryption policy documentation.
7. **Medium:** Compose uses development database credentials and exposes PostgreSQL/Redis ports on the host; these settings are local-only and unsuitable for deployment.

## Runtime and environment checks

- `docker compose ps`: unable to connect to Docker Desktop Linux engine; service state not verified.
- Backend: `py -m pytest -q` failed because pytest is not installed in the available Python 3.15 environment. `pytest -q` also was not found.
- Frontend: `npm test -- --run` passed (1 test); `npm run build` passed.
- `.env.example` contains placeholder development values and no observed real credentials. `.env` exists and is ignored; its contents were not displayed or inspected.
- No database connection, migrations, or data queries were attempted during this audit.

## External dependencies and manual actions

- Install/use a supported Python version and backend requirements to run backend tests and migrations.
- Start Docker Desktop to verify Compose health and the actual database/migration state.
- Select an identity/authentication approach and business user onboarding model before pilot exposure.
- Select AI and telephony vendors, create accounts, obtain credentials and caller ID, then verify India/regional support, webhook reachability, consent/recording policy, and costs.
- Obtain business policy decisions for consent capture, opt-out handling, retention, access, and escalation.
- Arrange backup storage, HTTPS/domain, secret management, monitoring, and deployment environment.

## Prioritized implementation plan

1. Restore a reproducible development environment and run backend tests against isolated SQLite/PostgreSQL; verify migrations and bootstrap against a read-only inspection of existing data.
2. Keep all real calling disabled; add consent/opt-out data and enforcement, durable failure behavior, active-agent checks, and concurrency-safe call idempotency.
3. Add authentication and tenant-scoped authorization before any dashboard/API exposure beyond a local trusted machine.
4. Complete API and dashboard operations for agents, workflows, customers/leads, appointments, calls, and retry/failure visibility.
5. Define provider-neutral conversation and telephony contracts, callback validation, and mock tests. Do not choose vendors until the owner selects them.
6. Document deployment, backups, retention, monitoring, and the pilot checklist; verify only after the owner supplies external setup and authorizes real provider testing.

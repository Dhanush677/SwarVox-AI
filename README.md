# SwarVox AI

Business voice automation dashboard and API for lead and appointment workflows.

## Components

- FastAPI, SQLAlchemy and Alembic backend
- React, TypeScript and Vite dashboard
- PostgreSQL and Redis services through Docker Compose
- Session authentication, business-scoped workflows and integration API credentials
- Tenant-scoped event ingestion with mock outbound calls

## Local setup

Install Docker Desktop and Docker Compose. From the project root:

```powershell
Copy-Item .env.example .env
```

Replace the placeholder database passwords in `.env` consistently in
`POSTGRES_PASSWORD`, `DATABASE_URL` and `DOCKER_DATABASE_URL`. Set a unique
random CSRF signing secret. Keep `.env` private. For an existing database,
use its existing credentials and review migration state before starting.

```powershell
docker compose up --build
```

Open http://localhost:5173 and API documentation at http://localhost:8000/docs.
Provision a dashboard owner using the backend's `app.services.provision_owner`
command; see [local setup](docs/LOCAL_SETUP.md). Integration credentials are
managed through the authenticated API. External events use
`POST /api/v1/integrations/events` with a bearer API key.

The workflow call provider is a simulation. Redis is available in Compose;
workflow processing currently runs in the request path.

## Development

See [local setup](docs/LOCAL_SETUP.md), [architecture](docs/architecture.md)
and [deployment](docs/DEPLOYMENT.md).

Backend: install `backend/requirements.txt` in Python 3.12 and run
`python -m pytest -q` from `backend`. Frontend: run `npm ci`,
`npm test -- --run` and `npm run build` from `frontend`.

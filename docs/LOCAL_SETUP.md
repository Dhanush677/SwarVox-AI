# Local Setup

## Prerequisites

- Docker Desktop with Compose v2.
- Python 3.12 and Node.js 22.
- A copy of `.env.example` named `.env` for backend configuration.

## Run with Docker

From the project root:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open `http://localhost:5173`; backend API docs are at `http://localhost:8000/docs`. PostgreSQL is exposed on port 5432 for local development. Do not expose these development services to a public network. The backend container runs `alembic upgrade head` before starting Uvicorn. Review migration state before pointing this container at any existing or production-like database.

## Run services separately

Start only local PostgreSQL with `docker compose up -d postgres`. In a Python 3.12 virtual environment, install `backend/requirements.txt`, set `DATABASE_URL` to the local PostgreSQL URL, then from `backend` run `alembic upgrade head` and `uvicorn app.main:app --reload`. In `frontend`, run `npm ci` and `npm run dev`. When opening Vite at `http://localhost:5173`, set `VITE_API_BASE_URL=http://localhost:8000`; use `127.0.0.1` for both frontend and API only if you open Vite at `http://127.0.0.1:5173`. Keep the hostname consistent so the browser can send the session cookie.

## Tests

From `backend`: `python -m pytest -q`. From `frontend`: `npm test -- --run` and `npm run build`.

The backend test fixture sets `DATABASE_URL=sqlite://` and `ENVIRONMENT=test` to avoid developer services. Never point tests at the pilot/production database. Do not reset volumes or run destructive SQL to repair setup.

## Configuration

`.env.example` has placeholder local values only. Replace secrets for any shared environment and keep `.env` out of version control. The current source defaults to SQLite when environment configuration is absent; explicitly set `DATABASE_URL` in all intended environments.

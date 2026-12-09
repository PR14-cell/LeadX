# FastAPI backend

This module provides the FastAPI foundation, healthcare relational schema, and database-backed practice management. It does not implement healthcare discovery, provider research, enrichment, AI, MCP, Celery, authentication, or authorization.

## Architecture

- `app/main.py` builds the FastAPI application, configures CORS and structured JSON logging, and manages database/Redis client lifetimes.
- `app/core/` validates environment settings and installs safe, centralized error responses.
- `app/api/v1/` contains the versioned API, health routes, and practice endpoints.
- `app/db/` contains the synchronous SQLAlchemy 2 engine, transaction-scoped session dependency, declarative base, UUID and UTC timestamp support.
- `app/repositories/` contains parameterized SQLAlchemy data-access queries; `app/services/` contains normalization, duplicate detection, business rules, and audit-event creation.
- `app/models/` contains the practice/provider/location, research/provenance/cache, and security/audit models.
- `app/services/redis_client.py` wraps the authenticated redis-py client and exposes ping/close operations.
- `alembic/` contains the migration environment, the preserved pgvector extension bootstrap, and a static migration for all 26 registered ORM tables.

## Python setup

Use Python 3.12 or newer. From the repository root in PowerShell:

```powershell
python -m venv apps/api/.venv
apps/api/.venv/Scripts/python -m pip install -r apps/api/requirements-dev.txt
```

Runtime and development dependency pins are in `requirements.txt` and `requirements-dev.txt`. Ruff and pytest configuration is in `pyproject.toml`.

## Environment variables

The application reads configuration from its process environment and, for local development, the repository-root `.env` if present. Process environment values take precedence. The Docker image receives settings through Compose; it does not copy `.env` into the image.

Required API settings:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy `postgresql+psycopg` URL for the restricted runtime role. |
| `REDIS_URL` | Authenticated `redis://` or `rediss://` URL. |

Optional settings: `APP_NAME`, `APP_VERSION`, `APP_ENV` (`development`, `test`, `production`), `LOG_LEVEL`, `DATABASE_POOL_SIZE`, `DATABASE_MAX_OVERFLOW`, and `CORS_ORIGINS` (JSON array of HTTP(S) origins). The settings model masks connection URLs in representations and rejects invalid schemes/origins.

URL passwords containing reserved characters must be percent-encoded. `.env.example` contains placeholders only. Generate distinct values for `POSTGRES_PASSWORD`, `POSTGRES_APP_PASSWORD`, and `REDIS_PASSWORD`; never reuse production credentials from a local environment.

## Database roles and migrations

`POSTGRES_USER` is the PostgreSQL bootstrap administrator. It is not used by the API. `POSTGRES_APP_USER` is created as a separate role with `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOREPLICATION`, `NOBYPASSRLS`, and `NOINHERIT`. It receives connection, schema usage, and DML/sequence permissions required for runtime, including default DML grants on future objects created by the migration owner.

`DATABASE_URL` uses the restricted application role. `MIGRATION_DATABASE_URL` uses the migration role and is consumed by Alembic only. Revision `0001_enable_pgvector` remains unchanged; revision `0340f5a1c232` creates the existing ORM schema and practice uniqueness indexes. It does not drop or rewrite pre-existing tables. Review the target schema and take a verified backup before applying migrations to any non-disposable database. Run locally from PowerShell:

```powershell
Set-Location apps/api
$env:MIGRATION_DATABASE_URL = 'postgresql+psycopg://<migration-role>:<url-encoded-password>@127.0.0.1:5432/<database>'
.\.venv\Scripts\python.exe -m alembic upgrade head
```

The Docker migration profile is optional and reserved for deployment workflows. For a **new PostgreSQL volume**, the init scripts create pgvector and provision the runtime role on first database initialization. For an **existing volume**, PostgreSQL does not rerun those scripts. After taking a backup and verifying `.env`, apply role provisioning explicitly:

```powershell
docker compose up -d db
docker compose exec -T db sh /docker-entrypoint-initdb.d/002-create-runtime-role.sh
docker compose --profile migration run --rm api-migrate
```

This changes roles and grants in place; it does not drop the volume or application tables. The script aborts if the configured runtime-role name already belongs to an unmarked or privileged role; inspect the role and choose an unused name or have a database administrator reconcile it deliberately. Review the script and take a verified backup before applying it to non-local data. Existing tables receive DML grants; future tables get matching default privileges only when created by `POSTGRES_USER`, the configured migration owner. Do not change the migration owner without updating default privileges.

## API endpoints

- `GET /` reports API identity and process health.
- `GET /api/v1/` reports the API version.
- `GET /api/v1/health` reports application health only.
- `GET /api/v1/health/database` executes `SELECT 1`; returns `503` when PostgreSQL is unavailable.
- `GET /api/v1/health/redis` executes Redis `PING`; returns `503` when Redis is unavailable.
- `GET /api/v1/entities/practices` searches and lists active practices by default. Query parameters: `search`, `specialty_id`, `location_id`, `verification_status`, `status`, `limit`, `offset`, `sort_by`, and `sort_order`.
- `POST /api/v1/entities/practices` creates a practice and optional specialty links.
- `GET /api/v1/entities/practices/{practice_id}` fetches a practice.
- `PATCH /api/v1/entities/practices/{practice_id}` updates supplied fields.
- `DELETE /api/v1/entities/practices/{practice_id}` archives the practice without deleting its record.
- OpenAPI JSON: `/openapi.json`; interactive docs: `/docs`; ReDoc: `/redoc`.

Dependency health responses expose only the dependency name and status, not connection details or exception messages.
Database-backed practice requests return a sanitized `503` with `Retry-After` when a SQLAlchemy connection operation fails; the API process remains available while the database is down.

## Local Windows startup

Docker is not required for local development. Install Python 3.12+ and create the virtual environment from the repository root as described above. Set `DATABASE_URL` to a PostgreSQL URL for the restricted runtime role and `REDIS_URL` to an authenticated Redis URL. For native local services, use `127.0.0.1`, not the Compose DNS names `db` and `redis`.

```powershell
$env:POSTGRES_USER = '<bootstrap-role>'
$env:POSTGRES_APP_USER = '<restricted-runtime-role>'
$env:DATABASE_URL = 'postgresql+psycopg://<restricted-runtime-role>:<url-encoded-password>@127.0.0.1:5432/<database>'
$env:REDIS_URL = 'redis://:<url-encoded-password>@127.0.0.1:6379/0'
Set-Location apps/api
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

These are placeholders, not credentials. The process can start when PostgreSQL or Redis is unavailable; the corresponding dependency-health endpoint returns `503`. Do not use the bootstrap role in `DATABASE_URL`.

The API routes are `/`, `/api/v1/`, `/api/v1/health`, `/api/v1/health/database`, `/api/v1/health/redis`, and the practice routes under `/api/v1/entities/practices`. OpenAPI documentation is at `/docs`, with the JSON schema at `/openapi.json`.

## Local database setup

Install PostgreSQL 16 with pgvector and Redis locally using an approved installer if live checks are required. No local Windows PostgreSQL/Redis service or listener was found during the latest check. Configure a restricted PostgreSQL runtime role and an administrative migration role separately. Run Alembic with `MIGRATION_DATABASE_URL` only after verifying the target database and backup:

```powershell
Set-Location apps/api
$env:MIGRATION_DATABASE_URL = 'postgresql+psycopg://<migration-role>:<url-encoded-password>@127.0.0.1:5432/<database>'
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Revision `0001_enable_pgvector` enables the extension. Revision `0340f5a1c232` creates 26 tables from the existing ORM foundation, including core entities, research/cache/provenance, and security/audit tables. PostgreSQL execution has not yet been verified locally; the revision's upgrade and downgrade are tested against SQLite, which is not proof of PostgreSQL behavior. Do not run PostgreSQL role provisioning against an existing database until its script has been reviewed and a nonempty backup verified.

The API container and outbound network configuration are retained for eventual Docker deployment; local development does not use them. Compose service URLs in the root `.env.example` are intended for containers. Override connection URLs for host-run Uvicorn.

## Tests and checks

Mocked tests (no live PostgreSQL or Redis required):

```powershell
apps/api/.venv/Scripts/python -m pytest apps/api/tests -m "not integration"
apps/api/.venv/Scripts/python -m ruff check apps/api/app apps/api/alembic apps/api/tests
apps/api/.venv/Scripts/python -m compileall -q apps/api/app apps/api/alembic apps/api/tests
```

Separate live integration checks are in `tests/integration/`. They cover PostgreSQL/Redis connectivity and PostgreSQL migration head, table, UUID/JSON, pgvector-extension, and partial-index verification. They are skipped unless `RUN_INTEGRATION_TESTS=1` is set and valid host-reachable `DATABASE_URL` and `REDIS_URL` values are provided. A skipped integration test is not a successful connectivity check.

## Docker deployment image

The Dockerfile uses a pinned Python 3.12 slim base, installs runtime requirements only, runs as a non-root user, and includes a process-health check. `.dockerignore` excludes environment files and test/development-only files.

## Known limitations

- Docker Engine must be running to test the image and live service connections.
- The outbound-capable bridge isolates egress membership to the API but does not restrict destination hosts. Use a host firewall or controlled egress proxy/allowlist before production; no external API integrations are implemented in this milestone.
- The PostgreSQL bootstrap role remains available for administrative migrations. Protect its secret and do not pass it to the API.
- Authentication/authorization and rate limiting are not implemented. Audit events for practice create/update/archive use a null actor until authenticated users are introduced.
- PostgreSQL-specific migration execution, pgvector availability, role grants, and live persistence remain unverified. No current model declares a vector column or vector index; the extension bootstrap is preserved for later vector-backed features.
- External research adapters, monitoring/alerting, and production secret-manager integration are not implemented.
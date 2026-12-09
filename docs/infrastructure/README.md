# Infrastructure

## Services and local ports

| Service | Host port(s) | Purpose |
| --- | --- | --- |
| PostgreSQL 16 + pgvector | `5432` | Relational storage and vector extension |
| Redis | `6379` | Cache and future queue broker/backend |
| MinIO | `9000` API, `9001` console | S3-compatible local object storage |
| Mailpit | `1025` SMTP, `8025` web UI | Local-only email capture |

All published ports bind to `127.0.0.1` by default. PostgreSQL, Redis, MinIO, Mailpit, the API, and migration job communicate through the dedicated `app-internal` network. That network is internal and has no external route. The API alone also joins `api-egress`, a separate outbound-capable bridge; PostgreSQL, Redis, MinIO, Mailpit, and the migration job do not join it. No reverse proxy or public listener is configured.

The `api-egress` bridge limits which Compose service has a direct outbound route; it is not a destination allowlist and does not constrain the API container to specific domains. Before production, enforce approved destinations using host/network firewall policy or a controlled outbound proxy and monitor egress. No external API integrations are implemented yet.

## Credentials and persistence

`compose.yaml` provides safe local development defaults so `docker compose up -d` and Dockge deployments work out of the box; before any shared or production deployment, copy `.env.example` to `.env` and replace all placeholder database, Redis, and MinIO passwords with unique random values (and rotate any URL-embedded passwords to match). For lightweight deployments without PostgreSQL/Redis, use `compose.standalone.yaml` or the root `Dockerfile` with `STANDALONE_MODE=true` and `/data` SQLite persistence. The API receives only `DATABASE_URL` for the restricted runtime role and authenticated `REDIS_URL`; the one-shot `api-migrate` profile alone receives `MIGRATION_DATABASE_URL` for schema migrations. Redis health checks authenticate using the Redis container environment. Do not commit `.env`, certificates, keys, or backups. For production, inject secrets from the deployment platform's secret manager rather than copying local `.env` practices into production.

PostgreSQL, Redis AOF data, MinIO objects, and Mailpit's message database use named volumes. `docker compose down` preserves them. `docker compose down -v` removes them; use that only when intentionally deleting local state.

The `vector` extension is created by `infrastructure/postgres/init/001-enable-pgvector.sql` when PostgreSQL initializes an empty volume. On an existing volume, enable it explicitly with `docker compose exec db psql -U <POSTGRES_USER> -d <POSTGRES_DB> -c 'CREATE EXTENSION IF NOT EXISTS vector;'` after substituting the configured user and database.

`infrastructure/postgres/init/002-create-runtime-role.sh` provisions the restricted runtime role during first initialization. PostgreSQL does not rerun init scripts for an existing volume. Back up first, then apply role provisioning to an existing database with `docker compose exec -T db sh /docker-entrypoint-initdb.d/002-create-runtime-role.sh`. The transactional script is repeatable for the role it created, and aborts rather than repurposing an unmarked or privileged role with the configured name. It grants connection, schema usage, table DML, and sequence access; migrations use the separate bootstrap credential. Review the script and verify environment values before applying it to non-local data. The API service does not receive bootstrap credentials.

## Health and operations

Every container has a health check, restart policy, bounded log rotation, a configurable memory limit, and `no-new-privileges`. Use `./scripts/infra-health.ps1` for a concise health report. Health checks indicate service readiness, not application-level correctness.

PostgreSQL custom-format backup and an explicitly confirmed restore are provided in `scripts/`. Keep backups encrypted and outside the repository, restrict access, test restores in an isolated environment, and define retention and recovery objectives before production use. Restore is never automatic.

For MinIO backup, use a versioned S3-compatible client such as `mc` to mirror buckets to a separately secured destination. For a consistent point-in-time copy of the MinIO volume, stop writes and stop MinIO before taking a volume-level backup. Do not treat a live raw filesystem copy as a reliable backup. Protect backup credentials separately and periodically test recovery.

Before production deployment, review network exposure, TLS termination, secret rotation, least-privilege database and object-store identities, resource limits, storage capacity, monitoring/alerting, backup encryption/retention, recovery procedures, and image update policy. This development stack is not a production deployment template.
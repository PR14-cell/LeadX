# Operations scripts

Run these PowerShell scripts from any working directory; each locates the repository root itself. Docker Compose v2 and a configured `.env` file are required.

- `./scripts/infra-up.ps1` starts the services in the background.
- `./scripts/infra-down.ps1` stops and removes containers but preserves named volumes.
- `./scripts/infra-health.ps1` reports each service and returns a failure status unless all are running and healthy.
- `./scripts/backup-postgres.ps1` writes a custom-format dump under the ignored `backups/` directory; an output path can be supplied.
- `./scripts/restore-postgres.ps1 -BackupPath <path>` requires typing `RESTORE` and runs `pg_restore --clean --if-exists` against the configured database. Verify the target and take a backup first.

The restore script is intentionally interactive and is never invoked by startup or health-check scripts. It does not remove Docker volumes.
# Database Migrations

Alembic revision files live in `apps/api/alembic/versions/` and are the source of truth for application schema changes. The existing migration history is preserved:

- `0001_enable_pgvector` enables the pgvector extension and is not modified.
- `0340f5a1c232` creates the 26 current ORM tables, foreign keys, checks, unique constraints, and indexes, including practice search and duplicate-prevention indexes.

From PowerShell, with the API virtual environment installed and `MIGRATION_DATABASE_URL` set to the intended PostgreSQL migration role/database:

```powershell
Set-Location apps/api
.\.venv\Scripts\python.exe -m alembic history
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic check
```

The API runtime must use the restricted `DATABASE_URL`, not the migration/bootstrap credential. Confirm the target database and verify a backup before applying schema changes to any database containing user data. The downgrade from `0340f5a1c232` removes its application tables; it is intended for controlled rollback and will remove data stored in those tables. It leaves revision `0001` and the pgvector extension in place.

The migration has been exercised against a temporary SQLite catalog for structural/lifecycle and metadata-drift coverage. PostgreSQL-specific execution and the pgvector extension still require a configured PostgreSQL 16 instance and have not been claimed as verified. No current ORM model uses a vector column or vector index.
#!/bin/sh
set -eu

: "${POSTGRES_USER:?POSTGRES_USER must name the bootstrap administrator}"
: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required for administrative initialization}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${POSTGRES_APP_USER:?POSTGRES_APP_USER is required}"
: "${POSTGRES_APP_PASSWORD:?POSTGRES_APP_PASSWORD is required}"

if [ "$POSTGRES_USER" = "$POSTGRES_APP_USER" ]; then
    printf '%s\n' 'Bootstrap and application database users must be different.' >&2
    exit 1
fi

case "$POSTGRES_APP_USER" in
    pg_*)
        printf '%s\n' 'The application database user cannot use a PostgreSQL-reserved pg_ name.' >&2
        exit 1
        ;;
esac

PGPASSWORD="$POSTGRES_PASSWORD" psql \
    --no-password \
    --username="$POSTGRES_USER" \
    --dbname="$POSTGRES_DB" \
    --set=ON_ERROR_STOP=1 <<'SQL'
\getenv app_user POSTGRES_APP_USER
\getenv app_password POSTGRES_APP_PASSWORD
\getenv migration_user POSTGRES_USER

BEGIN;

SELECT EXISTS (SELECT FROM pg_roles WHERE rolname = :'app_user') AS runtime_role_exists
\gset

\if :runtime_role_exists
SELECT COALESCE(
    obj_description(oid, 'pg_authid') = 'healthcare-lead-intelligence-runtime',
    false
) AS runtime_role_is_managed
FROM pg_authid
WHERE rolname = :'app_user'
\gset

\if :runtime_role_is_managed
\else
\echo 'Refusing to repurpose an existing role not managed by this project.'
\quit 1
\endif
\else
SELECT format(
    'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT',
    :'app_user',
    :'app_password'
)
\gexec
COMMENT ON ROLE :"app_user" IS 'healthcare-lead-intelligence-runtime';
\endif

SELECT NOT (
    rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
) AS runtime_role_is_restricted
FROM pg_roles
WHERE rolname = :'app_user'
\gset

\if :runtime_role_is_restricted
\else
\echo 'Refusing to alter an existing privileged role as the application runtime role.'
\quit 1
\endif

SELECT format('REVOKE %I FROM %I', granted.rolname, member.rolname)
FROM pg_auth_members AS membership
JOIN pg_roles AS granted ON granted.oid = membership.roleid
JOIN pg_roles AS member ON member.oid = membership.member
WHERE member.rolname = :'app_user'
\gexec

ALTER ROLE :"app_user"
    LOGIN PASSWORD :'app_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;

SELECT format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), :'app_user')
\gexec

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO :"app_user";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"app_user";
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO :"app_user";

ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_user" IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO :"app_user";
ALTER DEFAULT PRIVILEGES FOR ROLE :"migration_user" IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO :"app_user";
COMMIT;
SQL
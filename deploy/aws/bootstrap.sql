-- Run once via psql as the RDS administrator on an empty, dedicated target.
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF current_database() NOT IN ('quenya_live', 'quenya_rehearsal')
        OR to_regnamespace('quenya') IS NOT NULL THEN
        RAISE EXCEPTION 'Expected a fresh migration target';
    END IF;
END $$;
CREATE ROLE quenya_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA extensions;
CREATE EXTENSION vector WITH SCHEMA extensions;
CREATE EXTENSION pg_trgm WITH SCHEMA extensions;
GRANT USAGE ON SCHEMA extensions TO quenya_app;
SELECT format('GRANT CREATE, CONNECT ON DATABASE %I TO quenya_app', current_database()) \gexec
COMMIT;
\password quenya_app

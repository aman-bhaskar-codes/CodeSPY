-- Run once by the database admin (codespy_admin) right after Postgres first starts.
-- Two roles with no superuser rights: codespy_migrate owns the schema and runs migrations,
-- codespy_host is what the process connects as (all rights on the tables, no DDL, no ownership).
-- Passwords come in as psql variables:
--   psql -h 127.0.0.1 -U codespy_admin -d codespy -v migrate_pw="'...'" -v host_pw="'...'" -f roles.sql
CREATE ROLE codespy_migrate LOGIN PASSWORD :migrate_pw NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE codespy_host LOGIN PASSWORD :host_pw NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "citext";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";
CREATE EXTENSION IF NOT EXISTS "vector";
-- Historical grant roles that migrations refer to without checking: they must exist and be inert.
CREATE ROLE codespy_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
CREATE ROLE p2_api NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
CREATE ROLE p2_broker NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
CREATE ROLE p2_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;
ALTER DATABASE codespy OWNER TO codespy_migrate;
GRANT ALL ON SCHEMA public TO codespy_migrate;
GRANT USAGE ON SCHEMA public TO codespy_host;
ALTER DEFAULT PRIVILEGES FOR ROLE codespy_migrate IN SCHEMA public
  GRANT ALL ON TABLES TO codespy_host;
ALTER DEFAULT PRIVILEGES FOR ROLE codespy_migrate IN SCHEMA public
  GRANT ALL ON SEQUENCES TO codespy_host;
ALTER DEFAULT PRIVILEGES FOR ROLE codespy_migrate IN SCHEMA public
  GRANT EXECUTE ON FUNCTIONS TO codespy_host;

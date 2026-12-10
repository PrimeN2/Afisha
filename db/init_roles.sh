#!/bin/sh
set -eu

psql -X --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" --set ON_ERROR_STOP=1 <<'SQL'
\getenv owner_password DB_OWNER_PASSWORD
\getenv app_password DB_APP_PASSWORD
\getenv target_database POSTGRES_DB

CREATE ROLE afisha_owner LOGIN CREATEDB PASSWORD :'owner_password';
CREATE ROLE afisha_app LOGIN PASSWORD :'app_password';
ALTER DATABASE :"target_database" OWNER TO afisha_owner;
REVOKE ALL ON DATABASE :"target_database" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"target_database" TO afisha_app;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL

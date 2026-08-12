#!/bin/sh
set -eu

: "${POSTGRES_HOST:?POSTGRES_HOST is required}"
: "${POSTGRES_PORT:?POSTGRES_PORT is required}"
: "${POSTGRES_DB_NAME:?POSTGRES_DB_NAME is required}"
: "${DB_APP_ADMIN_USERNAME:?DB_APP_ADMIN_USERNAME is required}"
: "${DB_APP_ADMIN_PASSWORD:?DB_APP_ADMIN_PASSWORD is required}"
: "${DB_APP_WRITE_USERNAME:?DB_APP_WRITE_USERNAME is required}"
: "${DB_APP_WRITE_PASSWORD:?DB_APP_WRITE_PASSWORD is required}"

export PGPASSWORD="${DB_APP_ADMIN_PASSWORD}"

until pg_isready \
  --host "${POSTGRES_HOST}" \
  --port "${POSTGRES_PORT}" \
  --username "${DB_APP_ADMIN_USERNAME}" \
  --dbname "${POSTGRES_DB_NAME}" >/dev/null 2>&1; do
  sleep 2
done

migration_directory="/app/backend/migrations/sql"

for migration_file_path in "${migration_directory}"/*.sql; do
  if [ ! -f "${migration_file_path}" ]; then
    echo "Database migration files were not found in ${migration_directory}." >&2
    exit 1
  fi

  echo "Applying database migration: $(basename "${migration_file_path}")"
  psql \
    --host "${POSTGRES_HOST}" \
    --port "${POSTGRES_PORT}" \
    --username "${DB_APP_ADMIN_USERNAME}" \
    --dbname "${POSTGRES_DB_NAME}" \
    -v ON_ERROR_STOP=1 \
    -f "${migration_file_path}"
done

sh /app/scripts/postgres/refresh-app-grants.sh

# Проверка идёт под runtime write-role и целиком откатывается: в аналитику и аудит
# не попадают служебные значения, но отсутствие partition/grant останавливает deploy.
export PGPASSWORD="${DB_APP_WRITE_PASSWORD}"
psql \
  --host "${POSTGRES_HOST}" \
  --port "${POSTGRES_PORT}" \
  --username "${DB_APP_WRITE_USERNAME}" \
  --dbname "${POSTGRES_DB_NAME}" \
  -v ON_ERROR_STOP=1 <<'SQL'
BEGIN;

INSERT INTO analytics.session_daily (
  event_day,
  entry_route_key,
  locale_code,
  storage_mode,
  session_count
) VALUES (
  CURRENT_DATE,
  '__migration_smoke__',
  'ru',
  'session',
  1
);

INSERT INTO analytics.section_view_daily (
  event_day,
  route_key,
  section_key,
  locale_code,
  view_source,
  view_count
) VALUES (
  CURRENT_DATE,
  '__migration_smoke__',
  '__migration_smoke__',
  'ru',
  'viewport_visible',
  1
);

INSERT INTO analytics.section_click_daily (
  event_day,
  route_key,
  section_key,
  action_key,
  locale_code,
  click_count
) VALUES (
  CURRENT_DATE,
  '__migration_smoke__',
  '__migration_smoke__',
  '__migration_smoke__',
  'ru',
  1
);

INSERT INTO audit.admin_action_log (
  occurred_at,
  actor_login,
  action_code,
  entity_type,
  entity_key,
  result_code
) VALUES (
  NOW(),
  '__migration_smoke__',
  'migration_smoke',
  'database_partition',
  'default',
  'rolled_back'
);

ROLLBACK;
SQL

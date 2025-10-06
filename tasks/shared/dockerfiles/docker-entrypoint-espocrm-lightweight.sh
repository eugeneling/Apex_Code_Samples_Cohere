#!/usr/bin/env bash
set -euo pipefail

log(){ printf "[startup] %s\n" "$*"; }

DATA="${POSTGRES_DATA:-/var/lib/postgresql/data}"

# Detect Debian Postgres bindir (e.g., /usr/lib/postgresql/15/bin)
if command -v psql >/dev/null 2>&1; then
  PGVER="$(psql --version | awk '{print $3}' | cut -d. -f1)"
else
  echo "[startup] ERROR: psql not found" >&2; exit 1
fi
BINDIR="/usr/lib/postgresql/${PGVER}/bin"
export PATH="$BINDIR:$PATH"

log "PostgreSQL ${PGVER}, data dir: ${DATA}"
mkdir -p "$DATA"
chown -R postgres:postgres "$DATA"

# Initialize cluster if empty
if [ ! -s "$DATA/PG_VERSION" ]; then
  log "Running initdb…"
  su -s /bin/bash -c "initdb -D '$DATA' --encoding=UTF8" postgres
  # Bind only to loopback; trust only local connections
  { echo "listen_addresses = '127.0.0.1'"; } >> "$DATA/postgresql.conf"
  cat > "$DATA/pg_hba.conf" <<'HBA'
local   all   all                 trust
host    all   all   127.0.0.1/32  trust
HBA
  chown postgres:postgres "$DATA/postgresql.conf" "$DATA/pg_hba.conf"
fi

# Start Postgres in background, log to a file the postgres user owns
log "Starting postgres…"
su -s /bin/bash -c "nohup postgres -D '$DATA' \
  -c shared_buffers='${PG_SHARED_BUFFERS:-256MB}' \
  -c fsync=off -c synchronous_commit=off -c full_page_writes=off \
  >> '$DATA/postgres.log' 2>&1 & disown" postgres

# Wait until it's accepting connections
log "Waiting for postgres on 127.0.0.1:5432…"
for i in $(seq 1 60); do
  if pg_isready -h 127.0.0.1 -p 5432 -q; then
    log "Postgres is ready."
    break
  fi
  sleep 1
  if [ "$i" -eq 60 ]; then
    log "ERROR: Postgres did not become ready in time. Tail: $(tail -n 20 "$DATA/postgres.log" 2>/dev/null || true)"
    exit 1
  fi
done

# Ensure role & DB exist
PSQL="psql -v ON_ERROR_STOP=1 --username=postgres"
su -s /bin/bash -c "$PSQL -tc \"SELECT 1 FROM pg_roles WHERE rolname='${POSTGRES_USER}'\" | grep -q 1 || $PSQL -c \"CREATE ROLE \\\"${POSTGRES_USER}\\\" LOGIN PASSWORD '${POSTGRES_PASSWORD}';\"" postgres
su -s /bin/bash -c "$PSQL -tc \"SELECT 1 FROM pg_database WHERE datname='${POSTGRES_DB}'\" | grep -q 1 || $PSQL -c \"CREATE DATABASE \\\"${POSTGRES_DB}\\\" OWNER \\\"${POSTGRES_USER}\\\" ENCODING 'UTF8';\"" postgres
log "Role & DB ensured."

# Hand off to Espo
# Hand off to Espo / Apache (robust path detection)
log "Starting Apache/Espo…"
if command -v docker-entrypoint.sh >/dev/null 2>&1; then
  exec docker-entrypoint.sh apache2-foreground
elif [ -x /usr/local/bin/docker-entrypoint.sh ]; then
  exec /usr/local/bin/docker-entrypoint.sh apache2-foreground
elif command -v apache2-foreground >/dev/null 2>&1; then
  exec apache2-foreground
elif command -v apachectl >/dev/null 2>&1; then
  exec apachectl -DFOREGROUND
else
  exec /usr/sbin/apache2 -DFOREGROUND
fi

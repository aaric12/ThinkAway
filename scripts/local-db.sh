# Source this file from the project root in bash or zsh on macOS/Linux.
# Use only for local development. Production must supply its own DATABASE_URL.
thinkaway_local_db() {
  case "${THINKAWAY_DB:-default}:${DATABASE_URL:-}" in
    neon*:*|*:*.neon.tech*)
      echo "Neon selected. Use a fresh shell for local PostgreSQL." >&2
      return 1 ;;
  esac
  if [ ! -f app/main.py ] || ! command -v pg_ctl >/dev/null; then
    echo "Open the repository root and put PostgreSQL tools on PATH." >&2
    return 1
  fi
  export PGDATA="$PWD/.work/pgdata" PGHOST="$PWD/.work" PGPORT=55321
  mkdir -p "$PGHOST" || return 1
  if [ ! -f "$PGDATA/PG_VERSION" ]; then
    initdb -D "$PGDATA" --auth-local=peer --auth-host=reject -E UTF8 --locale=C || return 1
  fi
  if ! pg_ctl -D "$PGDATA" status >/dev/null; then
    pg_ctl -D "$PGDATA" -l "$PGDATA/server.log" -o "-k '$PGHOST' -p $PGPORT -c listen_addresses=''" start || return 1
  fi
  local db
  for db in tripmate tripmate_test; do
    if ! psql -X -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='$db'" | grep -qx 1; then
      createdb "$db" || return 1
    fi
  done
  export DATABASE_URL="postgresql:///tripmate?host=$PGHOST&port=$PGPORT"
  export TEST_DATABASE_URL="postgresql:///tripmate_test?host=$PGHOST&port=$PGPORT"
}
thinkaway_local_db

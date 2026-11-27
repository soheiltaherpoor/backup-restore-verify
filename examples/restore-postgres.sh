#!/usr/bin/env bash
# Restore a gzip'd plain-SQL pg_dump into a throwaway PostgreSQL container and
# check that it contains data. Used as "restore_command" in the brv config.
#
# Needs: docker. brv provides BRV_BACKUP (the dump) and BRV_SCRATCH (a temp dir).
# Optional: BRV_PG_IMAGE (default postgres:16-alpine), BRV_EXPECT_TABLE (a table
# that must exist and have at least one row, e.g. public.users).
set -euo pipefail

IMAGE="${BRV_PG_IMAGE:-postgres:16-alpine}"
NAME="brv-pg-$$"

cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker run -d --name "$NAME" -e POSTGRES_PASSWORD=brv "$IMAGE" >/dev/null

for _ in $(seq 1 60); do
  if docker exec "$NAME" pg_isready -U postgres >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$NAME" pg_isready -U postgres >/dev/null

gunzip -c "$BRV_BACKUP" | docker exec -i "$NAME" psql -U postgres -v ON_ERROR_STOP=1 -q >/dev/null

if [ -n "${BRV_EXPECT_TABLE:-}" ]; then
  rows=$(docker exec "$NAME" psql -U postgres -tA -c "SELECT count(*) FROM ${BRV_EXPECT_TABLE}")
  echo "${BRV_EXPECT_TABLE}: ${rows} rows"
  [ "$rows" -gt 0 ]
fi
echo "restore ok"

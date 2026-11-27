#!/usr/bin/env bash
# Same idea for a gzip'd mysqldump. Optional: BRV_MYSQL_IMAGE (default mysql:8.0),
# BRV_EXPECT_TABLE as "schema.table".
set -euo pipefail

IMAGE="${BRV_MYSQL_IMAGE:-mysql:8.0}"
NAME="brv-mysql-$$"

cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker run -d --name "$NAME" -e MYSQL_ROOT_PASSWORD=brv "$IMAGE" >/dev/null

for _ in $(seq 1 120); do
  if docker exec "$NAME" mysqladmin -uroot -pbrv ping --silent >/dev/null 2>&1; then break; fi
  sleep 1
done
docker exec "$NAME" mysqladmin -uroot -pbrv ping --silent >/dev/null

gunzip -c "$BRV_BACKUP" | docker exec -i "$NAME" mysql -uroot -pbrv >/dev/null

if [ -n "${BRV_EXPECT_TABLE:-}" ]; then
  rows=$(docker exec "$NAME" mysql -uroot -pbrv -N -e "SELECT count(*) FROM ${BRV_EXPECT_TABLE}")
  echo "${BRV_EXPECT_TABLE}: ${rows} rows"
  [ "$rows" -gt 0 ]
fi
echo "restore ok"

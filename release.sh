#!/bin/bash
# Build/test isolated code; preserve the live project's config, compose and data.
set -Eeuo pipefail
cd "$(dirname "$0")"
STAGE="$PWD"
PROJECT_DIR="$PWD"
ROLLBACK=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --project-dir) PROJECT_DIR="$2"; shift 2;;
    --rollback) ROLLBACK="${2:-latest}"; shift "$#";;
    *) echo "Unknown argument: $1" >&2; exit 2;;
  esac
done
PROJECT_DIR=$(cd "$PROJECT_DIR" && pwd)
TS=$(date -u +%Y%m%dT%H%M%S)
IMG="tg-tgcollector:latest"
CANDIDATE="tg-tgcollector:release-$TS"
WEB="${TG_RELEASE_WEB:-http://127.0.0.1:58231}"
compose() { docker compose --project-directory "$PROJECT_DIR" -f "$PROJECT_DIR/docker-compose.yml" "$@"; }
healthy() {
  for i in $(seq 1 12); do
    if [ "$(docker inspect -f '{{.State.Health.Status}}' tgcollector 2>/dev/null || true)" = healthy ]; then return 0; fi
    sleep 5
  done
  return 1
}
smoke() {
  for path in / /admin/login /gallery /healthz; do
    curl --fail --silent --output /dev/null --max-time 5 "$WEB$path" || return 1
  done
}
compose config -q
if [ -n "$ROLLBACK" ]; then
  if [ "$ROLLBACK" = latest ]; then
    ROLLBACK=$(docker images tg-tgcollector --format '{{.Tag}}' | sort | awk '/^prev-/{last=$0} END{print last}')
    [ -n "$ROLLBACK" ] || { echo 'No previous image'; exit 1; }
    ROLLBACK="tg-tgcollector:$ROLLBACK"
  fi
  docker image inspect "$ROLLBACK" >/dev/null
  docker tag "$ROLLBACK" "$IMG"
  compose up -d --no-build --force-recreate tgcollector
  healthy && smoke
  exit $?
fi
# Back up the RUNNING image before building, not the latest tag after building.
OLD_IMAGE=$(docker inspect -f '{{.Image}}' tgcollector)
MEMORY=$(compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["tgcollector"].get("mem_limit") or 536870912)')
docker tag "$OLD_IMAGE" "tg-tgcollector:prev-$TS"
docker build --label "tg.release=$TS" -t "$CANDIDATE" "$STAGE"
# Candidate environment, no live credentials, data or Telegram sessions.
docker run --rm --network none --read-only --memory "$MEMORY" --memory-swap "$MEMORY" --cpus 2 --tmpfs /tmp:size=64m \
  -e TG_DATA_DIR=/tmp/tg-test -e TG_CONFIG=/tmp/no-config.yaml \
  -v "$STAGE/tests:/app/tests:ro" -v "$STAGE/release.py:/app/release.py:ro" -v "$STAGE/release.sh:/app/release.sh:ro" "$CANDIDATE" python -m unittest discover -s tests -q
# Validate the real config read-only with the new image before changing the service.
docker run --rm --network none --read-only --tmpfs /tmp \
  -v "$PROJECT_DIR/config.yaml:/tmp/config.yaml:ro" "$CANDIDATE" \
  python -c 'import yaml; c=yaml.safe_load(open("/tmp/config.yaml")); assert isinstance(c,dict) and c'
# Real models, read-only config/model mounts, no sessions or application database.
docker run --rm --network none --read-only --memory "$MEMORY" --memory-swap "$MEMORY" --cpus 2 --tmpfs /tmp:size=64m \
  -v "$PROJECT_DIR/config.yaml:/tmp/config.yaml:ro" -v "$PROJECT_DIR/data/model:/data/model:ro" \
  "$CANDIDATE" python -m app.model_check
# Online backups are durable; migrations execute only on disposable copies.
mkdir -p "$STAGE/database-backup"
docker run --rm --network none --read-only --tmpfs /tmp \
  -v "$PROJECT_DIR/data:/snapshot:ro" -v "$STAGE/database-backup:/backup:rw" \
  "$CANDIDATE" python -m app.preflight
# Keep the validated online snapshot with the normal rotating DB backups.
mkdir -p "$PROJECT_DIR/data/db-backups"
cp "$STAGE/database-backup/collector.db" "$PROJECT_DIR/data/db-backups/collector-release-$TS.db"
SWITCHED=0
recover() {
  code=$?
  trap - ERR
  if [ "$SWITCHED" = 1 ]; then
    echo 'Release failed; restoring the previously running image' >&2
    docker tag "$OLD_IMAGE" "$IMG"
    compose up -d --no-build --force-recreate tgcollector
    healthy && smoke || echo 'Rollback health check failed' >&2
  fi
  exit "$code"
}
trap recover ERR
SWITCHED=1
docker tag "$CANDIDATE" "$IMG"
compose up -d --no-build --force-recreate tgcollector
healthy
smoke
[ "$(docker inspect -f '{{.Image}}' tgcollector)" = "$(docker image inspect -f '{{.Id}}' "$CANDIDATE")" ]
# Keep the source checkout consistent with the image after successful validation.
if [ "$STAGE" != "$PROJECT_DIR" ]; then
  cp -a "$STAGE/app/." "$PROJECT_DIR/app/"
  cp "$STAGE/Dockerfile" "$STAGE/requirements.txt" "$PROJECT_DIR/"
fi
printf '%s\n' "$CANDIDATE" > "$STAGE/deployed-image.txt"
trap - ERR
echo "Release complete: $CANDIDATE; rollback: tg-tgcollector:prev-$TS"
python3 "$STAGE/app/release_images.py" --apply || echo 'Image retention failed; inspect old tags manually' >&2
if [ "$STAGE" != "$PROJECT_DIR" ]; then
  cd "$PROJECT_DIR"
  rm -rf -- "$STAGE"
fi

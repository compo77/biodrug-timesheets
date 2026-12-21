#!/usr/bin/env bash
# Deploy the ARM64 image to a Raspberry Pi (Docker only, no compose needed).
# Usage: RPI_HOST=user@raspberrypi.local ./deploy/rpi5/deploy.sh <image.tar> [timesheets.db]
# The web UI is published on port 8005. Data lives in $REMOTE_DIR/data.
#
# The database on the Pi is never touched by a normal deploy. The optional
# <timesheets.db> is only used to seed a Pi that has no database yet; without it
# the app creates an empty one on first start. To deliberately replace an existing
# database, set FORCE_DB=1.
#
# Every deploy first copies the current database to data/backups/timesheets-<time>.db
# (the newest $KEEP_BACKUPS copies are kept, default 20).
set -euo pipefail
: "${RPI_HOST:?Set RPI_HOST, e.g. RPI_HOST=user@raspberrypi.local}"
IMAGE_TAR="${1:?path to image tarball}"
DB_FILE="${2:-}"
REMOTE_DIR="${REMOTE_DIR:-/home/compo/biodrug-timesheets}"
NAME="${CONTAINER_NAME:-biodrug-timesheets}"
PORT="${PORT:-8005}"
FORCE_DB="${FORCE_DB:-0}"
KEEP_BACKUPS="${KEEP_BACKUPS:-20}"
IMAGE="biodrug-timesheets:arm64"

[ -f "$IMAGE_TAR" ] || { echo "Image tarball not found: $IMAGE_TAR" >&2; exit 1; }
if [ -n "$DB_FILE" ] && [ ! -f "$DB_FILE" ]; then
  echo "Database file not found: $DB_FILE" >&2
  exit 1
fi

ssh "$RPI_HOST" "mkdir -p '$REMOTE_DIR/data'"

# Decide what to do with the database before anything is uploaded.
UPLOAD_DB=0
if [ -n "$DB_FILE" ]; then
  if ssh "$RPI_HOST" "test -e '$REMOTE_DIR/data/timesheets.db'"; then
    if [ "$FORCE_DB" = "1" ]; then
      echo "FORCE_DB=1: the database on the Pi will be replaced (a backup is kept)."
      UPLOAD_DB=1
    else
      echo "A database already exists on the Pi; it is left untouched and $DB_FILE is ignored."
      echo "(Set FORCE_DB=1 to replace it.)"
    fi
  else
    UPLOAD_DB=1
  fi
fi

scp "$IMAGE_TAR" "$RPI_HOST:$REMOTE_DIR/image.tar"
if [ "$UPLOAD_DB" = "1" ]; then
  # Uploaded next to the live file; swapped in only after the container is stopped.
  scp "$DB_FILE" "$RPI_HOST:$REMOTE_DIR/data/timesheets.db.incoming"
fi

ssh "$RPI_HOST" bash -s <<REMOTE
set -euo pipefail
cd '$REMOTE_DIR'
docker load -i image.tar && rm -f image.tar

# Create the env file once; keep an existing SECRET_KEY on redeploys.
if [ ! -f .env ]; then
  printf 'SECRET_KEY=%s\nCOMPANY_NAME=BioDrug\nCOUNTRY_HOLIDAYS=SK\nSESSION_COOKIE_SECURE=0\n' "\$(openssl rand -hex 32)" > .env
  chmod 600 .env
fi

docker rm -f '$NAME' >/dev/null 2>&1 || true

# The container is stopped now, so the database file can be copied and swapped safely.
if [ -e data/timesheets.db ]; then
  mkdir -p data/backups
  backup="data/backups/timesheets-\$(date +%Y%m%d-%H%M%S).db"
  cp -p data/timesheets.db "\$backup"
  echo "Database backed up as $REMOTE_DIR/\$backup"
  ls -1t data/backups/timesheets-*.db | tail -n +\$(($KEEP_BACKUPS + 1)) | xargs -r rm -f
fi
if [ -f data/timesheets.db.incoming ]; then
  mv -f data/timesheets.db.incoming data/timesheets.db
  rm -f data/timesheets.db-wal data/timesheets.db-shm data/timesheets.db-journal
fi

docker run -d --name '$NAME' --restart unless-stopped \
  --env-file .env \
  -e DATABASE_URL=sqlite:////app/instance/timesheets.db \
  -p '$PORT:8000' \
  -v '$REMOTE_DIR/data:/app/instance' \
  '$IMAGE'
docker ps --filter name='$NAME' --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
REMOTE

echo "Done. Open http://<pi-address>:$PORT"

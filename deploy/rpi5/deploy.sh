#!/usr/bin/env bash
# Deploy the ARM64 image and database to a Raspberry Pi (Docker only, no compose needed).
# Usage: RPI_HOST=compo@192.168.0.216 ./deploy/rpi5/deploy.sh <image.tar> <timesheets.db>
# The web UI is published on port 8005. Data lives in $REMOTE_DIR/data.
set -euo pipefail
: "${RPI_HOST:?Set RPI_HOST, e.g. RPI_HOST=compo@192.168.0.216}"
IMAGE_TAR="${1:?path to image tarball}"
DB_FILE="${2:?path to timesheets.db}"
REMOTE_DIR="${REMOTE_DIR:-/home/compo/biodrug-timesheets}"
NAME="${CONTAINER_NAME:-biodrug-timesheets}"
PORT="${PORT:-8005}"
IMAGE="biodrug-timesheets:arm64"

ssh "$RPI_HOST" "mkdir -p '$REMOTE_DIR/data'"
scp "$IMAGE_TAR" "$RPI_HOST:$REMOTE_DIR/image.tar"
scp "$DB_FILE" "$RPI_HOST:$REMOTE_DIR/data/timesheets.db"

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
docker run -d --name '$NAME' --restart unless-stopped \
  --env-file .env \
  -e DATABASE_URL=sqlite:////app/instance/timesheets.db \
  -p '$PORT:8000' \
  -v '$REMOTE_DIR/data:/app/instance' \
  '$IMAGE'
docker ps --filter name='$NAME' --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
REMOTE

echo "Done. Open http://<pi-address>:$PORT"

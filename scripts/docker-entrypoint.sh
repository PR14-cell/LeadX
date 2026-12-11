#!/bin/sh
set -eu

export STANDALONE_MODE="${STANDALONE_MODE:-true}"
export DISCOVERY_CACHE_PATH="${DISCOVERY_CACHE_PATH:-/data/discovery_cache.sqlite}"
export INTERNAL_API_URL="${INTERNAL_API_URL:-http://127.0.0.1:8000}"

# Ensure persistent /data volume (including existing volumes from older images) is writable,
# then drop privileges cleanly from root to unprivileged user `leadx`.
if [ "$(id -u)" -eq 0 ] && [ "${1:-}" != "--as-leadx" ]; then
  mkdir -p /data
  chown -R leadx:leadx /data
  exec python3 -c "import os, pwd; pw = pwd.getpwnam('leadx'); os.environ['HOME'] = pw.pw_dir; os.environ['USER'] = pw.pw_name; os.setgid(pw.pw_gid); os.setuid(pw.pw_uid); os.execv('/bin/sh', ['/bin/sh', '/usr/local/bin/docker-entrypoint.sh', '--as-leadx'])"
fi

mkdir -p /data 2>/dev/null || true

uvicorn app.main:app --app-dir /app/api --host 127.0.0.1 --port 8000 &
API_PID=$!

cleanup() {
  kill "$API_PID" 2>/dev/null || true
}
trap cleanup INT TERM EXIT

# Wait up to 20s for internal API readiness before opening web traffic
i=0
while [ "$i" -lt 40 ]; do
  if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=1)" >/dev/null 2>&1; then
    break
  fi
  i=$((i + 1))
  sleep 0.5
done

export HOSTNAME=0.0.0.0
export PORT="${PORT:-3000}"
exec node /app/web/server.js

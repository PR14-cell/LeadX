#!/bin/sh
set -eu

export STANDALONE_MODE="${STANDALONE_MODE:-true}"
export DISCOVERY_CACHE_PATH="${DISCOVERY_CACHE_PATH:-/data/discovery_cache.sqlite}"
export INTERNAL_API_URL="${INTERNAL_API_URL:-http://127.0.0.1:8000}"

# Ensure persistent /data volume (including existing volumes from older images) is writable,
# then drop privileges cleanly (including clearing supplementary groups) to `leadx`.
if [ "$(id -u)" -eq 0 ] && [ "${1:-}" != "--as-leadx" ]; then
  mkdir -p /data
  chown -R leadx:leadx /data
  exec python3 -c "import os, pwd; pw = pwd.getpwnam('leadx'); os.environ['HOME'] = pw.pw_dir; os.environ['USER'] = pw.pw_name; os.setgroups([]); os.setgid(pw.pw_gid); os.setuid(pw.pw_uid); os.execv('/bin/sh', ['/bin/sh', '/usr/local/bin/docker-entrypoint.sh', '--as-leadx'])"
fi

mkdir -p /data 2>/dev/null || true

uvicorn app.main:app --app-dir /app/api --host 127.0.0.1 --port 8000 &
API_PID=$!
WEB_PID=""

cleanup() {
  if [ -n "$WEB_PID" ]; then
    kill -TERM "$WEB_PID" 2>/dev/null || true
  fi
  kill -TERM "$API_PID" 2>/dev/null || true
  if [ -n "$WEB_PID" ]; then
    wait "$WEB_PID" 2>/dev/null || true
  fi
  wait "$API_PID" 2>/dev/null || true
}
trap cleanup INT TERM

# Wait up to 20s for internal API readiness before opening web traffic
API_READY=0
i=0
while [ "$i" -lt 40 ]; do
  if ! kill -0 "$API_PID" 2>/dev/null; then
    echo "LeadX API exited during startup." >&2
    exit 1
  fi
  if python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=1)" >/dev/null 2>&1; then
    API_READY=1
    break
  fi
  i=$((i + 1))
  sleep 0.5
done

if [ "$API_READY" -ne 1 ]; then
  echo "LeadX API did not become healthy within 20s." >&2
  cleanup
  exit 1
fi

export HOSTNAME=0.0.0.0
export PORT="${PORT:-3000}"
node /app/web/server.js &
WEB_PID=$!

# Supervise both processes so SIGTERM cleanly stops uvicorn and either crash exits container
while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null; do
  sleep 1
done

STATUS=0
if ! kill -0 "$API_PID" 2>/dev/null; then
  echo "LeadX API process exited unexpectedly." >&2
  STATUS=1
elif ! kill -0 "$WEB_PID" 2>/dev/null; then
  echo "LeadX Web process exited unexpectedly." >&2
  STATUS=1
fi
cleanup
exit "$STATUS"

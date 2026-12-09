#!/bin/bash
# Jalankan desktop sandbox: server RFB (python) + websockify + noVNC.
#   bash runtime/start.sh
#
# Port 6080 (0.0.0.0)  -> websockify, diekspos platform sebagai preview noVNC
# Port 5900 (localhost)-> server RFB desktop (tidak diekspos)
set -u

ROOT="$(cd "$(dirname "$0")" && pwd)"
LOG_DIR="$ROOT/log"
mkdir -p "$LOG_DIR"

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONUNBUFFERED=1

NOVNC_DIR="$ROOT/vendor/novnc"
CF_BIN="$ROOT/vendor/bin/cloudflared"
[ -x "$CF_BIN" ] || CF_BIN="$HOME/local/bin/cloudflared"
CF_LOG="$LOG_DIR/cloudflared.log"
LAST_CF_TRY=0
RFB_PORT="${RFB_PORT:-5900}"
WEB_PORT="${WEB_PORT:-6080}"
WIDTH="${WIDTH:-1440}"
HEIGHT="${HEIGHT:-900}"
FPS="${FPS:-25}"

if [ ! -f "$NOVNC_DIR/vnc.html" ] || [ ! -f "$ROOT/vendor/fonts/ttf/DejaVuSansMono.ttf" ]; then
  echo "asett runtime belum lengkap, menjalankan setup.sh ..."
  bash "$ROOT/setup.sh"
fi

pkill -f "desktop --host 127.0.0.1 --port ${RFB_PORT}" 2>/dev/null
pkill -f "websockify.*:${WEB_PORT}" 2>/dev/null
sleep 0.5

start_desktop() {
  python3 -m desktop --host 127.0.0.1 --port "$RFB_PORT" \
    --width "$WIDTH" --height "$HEIGHT" --fps "$FPS" >> "$LOG_DIR/desktop.log" 2>&1 &
  echo $! > "$LOG_DIR/desktop.pid"
}

start_websockify() {
  python3 -m websockify --web="$NOVNC_DIR" --heartbeat=10 --verbose \
    "0.0.0.0:${WEB_PORT}" "127.0.0.1:${RFB_PORT}" >> "$LOG_DIR/websockify.log" 2>&1 &
  echo $! > "$LOG_DIR/websockify.pid"
}

start_cloudflared() {
  [ -x "$CF_BIN" ] || return 0
  LAST_CF_TRY=$SECONDS
  : > "$CF_LOG"
  nohup "$CF_BIN" tunnel --url "http://localhost:${WEB_PORT}" \
    --no-autoupdate --protocol http2 --edge-ip-version 4 >> "$CF_LOG" 2>&1 &
  echo $! > "$LOG_DIR/cloudflared.pid"
  (
    for _ in $(seq 1 20); do
      sleep 1
      url=$(grep -ao 'https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com' "$CF_LOG" | grep -v '//api\.' | head -1)
      if [ -n "$url" ]; then
        echo "$url" > "$LOG_DIR/cloudflared.url"
        echo "Cloudflare Tunnel URL: $url"
        echo "noVNC via tunnel: ${url}/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path="
        return
      fi
    done
    echo "cloudflared: tunnel tidak terbentuk (egress ke api.trycloudflare.com / *.argotunnel.com diblokir)."
    echo "           preview platform port ${WEB_PORT} tetap bisa dipakai dari luar."
  ) &
}

start_websockify
start_desktop
if [ -x "$CF_BIN" ]; then
  start_cloudflared
else
  echo "cloudflared belum terpasang (opsional): bash runtime/setup.sh"
fi

sleep 3
for _ in 1 2 3 4 5; do
  pgrep -f "websockify.*:${WEB_PORT}" >/dev/null && break
  sleep 1
done
if ! pgrep -f "websockify.*:${WEB_PORT}" >/dev/null; then
  echo "PERINGATAN: websockify gagal start, lihat $LOG_DIR/websockify.log"
fi
if ! pgrep -f "python3 -m desktop --host 127.0.0.1 --port ${RFB_PORT}" >/dev/null; then
  echo "PERINGATAN: server desktop gagal start, lihat $LOG_DIR/desktop.log"
fi

echo "Desktop jalan: ${WIDTH}x${HEIGHT}, websockify 0.0.0.0:${WEB_PORT} -> RFB 127.0.0.1:${RFB_PORT}"

# Alamat akses dari luar.
# URL publik diberikan platform (field ports[].url pada
# GET /api/chat/<chatId>/preview, bentuknya https://sbx-<hash>.arena.site).
# Domain itulah yang menyuntikkan token, BUKAN https://<port>-<id>.e2b.app.
PREVIEW_FILE="$LOG_DIR/preview.url"
if [ -n "${PREVIEW_URL:-}" ]; then
  printf '%s\n' "$PREVIEW_URL" > "$PREVIEW_FILE"
elif [ -s "$PREVIEW_FILE" ]; then
  PREVIEW_URL="$(head -1 "$PREVIEW_FILE")"
fi
if [ -n "${PREVIEW_URL:-}" ]; then
  echo "Preview noVNC (publik): ${PREVIEW_URL}/"
  echo "URL lengkap           : ${PREVIEW_URL}/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path="
elif [ -n "${E2B_SANDBOX_ID:-}" ]; then
  echo "Preview (butuh header e2b-traffic-access-token):"
  echo "  https://${WEB_PORT}-${E2B_SANDBOX_ID}.e2b.app/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path="
fi

# supervisor: jaga proses tetap hidup
while true; do
  sleep 20
  if ! pgrep -f "python3 -m desktop --host 127.0.0.1 --port ${RFB_PORT}" >/dev/null; then
    echo "server desktop mati, restart ..."
    start_desktop
  fi
  if ! pgrep -f "websockify.*:${WEB_PORT}" >/dev/null; then
    echo "websockify mati, restart ..."
    start_websockify
  fi
  if [ -x "$CF_BIN" ] && ! pgrep -f "cloudflared tunnel --url" >/dev/null \
     && [ $((SECONDS - LAST_CF_TRY)) -ge 300 ]; then
    echo "cloudflared tidak jalan, coba lagi ..."
    start_cloudflared
  fi
done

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

start_websockify
start_desktop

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
echo "Buka: /vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path="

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
done

#!/bin/bash
# Quick tunnel Cloudflare -> noVNC (SKILL.md Langkah 8), tanpa akun Cloudflare.
#   bash runtime/cloudflared.sh
#
# CATATAN SANDBOX INI: egress dibatasi per-SNI, sehingga
#   api.trycloudflare.com  (control-plane quick tunnel) dan
#   *.argotunnel.com       (edge untuk named tunnel)
# diblokir -> tunnel tidak bisa dibentuk dari dalam sandbox.
# Skrip ini tetap benar untuk lingkungan dengan internet terbuka.
set -u

ROOT="$(cd "$(dirname "$0")" && pwd)"
BIN="$ROOT/vendor/bin/cloudflared"
[ -x "$BIN" ] || BIN="$HOME/local/bin/cloudflared"
LOG_DIR="$ROOT/log"
LOG="$LOG_DIR/cloudflared.log"
WEB_PORT="${WEB_PORT:-6080}"
WAIT="${WAIT:-25}"

mkdir -p "$LOG_DIR"

if [ ! -x "$BIN" ]; then
  echo "cloudflared belum terpasang. Jalankan: bash runtime/setup.sh"
  exit 1
fi

pkill -f "cloudflared tunnel --url" 2>/dev/null
sleep 0.5

# HTTP/2 + IPv4: paling stabil untuk quick tunnel (SKILL.md 8.8)
nohup "$BIN" tunnel --url "http://localhost:${WEB_PORT}" \
  --no-autoupdate --protocol http2 --edge-ip-version 4 \
  > "$LOG" 2>&1 &
echo $! > "$LOG_DIR/cloudflared.pid"

URL=""
for _ in $(seq 1 "$WAIT"); do
  sleep 1
  URL="$(grep -ao 'https://[a-z0-9][a-z0-9-]*\.trycloudflare\.com' "$LOG" | grep -v '//api\.' | head -1)"
  [ -n "$URL" ] && break
  grep -q "failed to request quick Tunnel" "$LOG" && break
done

if [ -n "$URL" ]; then
  echo "$URL" > "$LOG_DIR/cloudflared.url"
  echo "Cloudflare Tunnel URL: $URL"
  echo "noVNC via tunnel:"
  echo "  ${URL}/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path="
  exit 0
fi

echo "Tunnel TIDAK terbentuk. Penyebab dari log:"
grep -a "failed to request quick Tunnel\|ERR\|error" "$LOG" | tail -3
echo
echo "Di sandbox ini penyebabnya adalah allowlist egress per-SNI"
echo "(api.trycloudflare.com / *.argotunnel.com diblokir)."
echo "Alternatif yang berfungsi: preview platform port ${WEB_PORT}."
exit 2

#!/bin/bash
# Pasang dependensi runtime desktop (idempotent, rootless).
#   bash runtime/setup.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
VENDOR="$ROOT/vendor"
NOVNC_VERSION="1.6.0"

mkdir -p "$VENDOR/fonts/ttf"

echo "[1/3] paket python (websockify, pillow, numpy, websockets) ..."
python3 -m pip install --user --break-system-packages --no-cache-dir \
  websockify pillow numpy websockets 2>&1 | tail -1

echo "[2/3] noVNC ${NOVNC_VERSION} ..."
if [ ! -f "$VENDOR/novnc/vnc.html" ]; then
  tmp="$(mktemp -d)"
  curl -sSL -m 180 -o "$tmp/novnc.tar.gz" \
    "https://github.com/novnc/noVNC/archive/refs/tags/v${NOVNC_VERSION}.tar.gz"
  mkdir -p "$VENDOR/novnc"
  tar xzf "$tmp/novnc.tar.gz" -C "$VENDOR/novnc" --strip-components=1
  rm -rf "$tmp"
  echo "      noVNC terpasang di $VENDOR/novnc"
else
  echo "      noVNC sudah ada"
fi

echo "[3/3] font DejaVu (dari wheel matplotlib) ..."
if [ ! -f "$VENDOR/fonts/ttf/DejaVuSansMono.ttf" ]; then
  tmp="$(mktemp -d)"
  python3 -m pip download --no-deps --only-binary=:all: --no-cache-dir \
    -d "$tmp" matplotlib >/dev/null 2>&1
  python3 - "$tmp" "$VENDOR/fonts/ttf" <<'PY'
import glob, os, sys, zipfile
src, dst = sys.argv[1], sys.argv[2]
want = ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf",
        "DejaVuSansMono.ttf", "DejaVuSansMono-Bold.ttf")
wheel = glob.glob(os.path.join(src, "*.whl"))[0]
with zipfile.ZipFile(wheel) as zf:
    for name in zf.namelist():
        base = os.path.basename(name)
        if base in want and "/fonts/ttf/" in name:
            with zf.open(name) as fh, open(os.path.join(dst, base), "wb") as out:
                out.write(fh.read())
PY
  rm -rf "$tmp"
  echo "      font terpasang"
else
  echo "      font sudah ada"
fi

echo "[4/4] cloudflared (dari paket npm; rilis GitHub diblokir di sandbox ini) ..."
if [ ! -x "$VENDOR/bin/cloudflared" ]; then
  tmp="$(mktemp -d)"
  mkdir -p "$VENDOR/bin"
  python3 - "$tmp" <<'CFPY'
import io, json, os, sys, tarfile, urllib.request

tmp = sys.argv[1]
pkg = "@vibelet/cloudflared-linux-x64"   # membundel binary cloudflared linux-x64
url = "https://registry.npmjs.org/" + pkg.replace("/", "%2f") + "/latest"
meta = json.load(urllib.request.urlopen(url, timeout=60))
tgz = meta["dist"]["tarball"]
print("      mengambil", tgz)
data = urllib.request.urlopen(tgz, timeout=600).read()
with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
    for member in tf.getmembers():
        if member.name.endswith("/cloudflared") and member.isfile():
            with open(os.path.join(tmp, "cloudflared"), "wb") as out:
                out.write(tf.extractfile(member).read())
            break
CFPY
  cp "$tmp/cloudflared" "$VENDOR/bin/cloudflared"
  chmod +x "$VENDOR/bin/cloudflared"
  rm -rf "$tmp"
fi
if [ -x "$VENDOR/bin/cloudflared" ]; then
  echo "      $("$VENDOR/bin/cloudflared" --version 2>/dev/null)"
  mkdir -p "$HOME/local/bin"
  cp -f "$VENDOR/bin/cloudflared" "$HOME/local/bin/cloudflared"
else
  echo "      PERINGATAN: cloudflared gagal diunduh"
fi

# Halaman root -> redirect ke noVNC (Langkah 7 SKILL.md)
cat > "$VENDOR/novnc/index.html" <<'HTML'
<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="0; url=vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=">
<title>Sandbox Desktop</title>
<style>body{background:#0b0f1a;color:#8ea0c0;font:14px system-ui,sans-serif;
display:flex;height:100vh;margin:0;align-items:center;justify-content:center}</style>
</head><body><p>Membuka desktop noVNC&hellip; <a style="color:#5cb8ff"
href="vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=">klik di sini</a> bila tidak otomatis.</p></body></html>
HTML

echo "Selesai. Jalankan: bash runtime/start.sh"

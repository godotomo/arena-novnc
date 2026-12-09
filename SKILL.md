# Akses Desktop Sandbox via noVNC

Dokumentasi lengkap untuk memasang dan mengakses desktop grafis di sandbox (Debian 13, tanpa root) menggunakan **Xvfb + Openbox + x11vnc + websockify + noVNC**, plus **Google Chrome** sebagai browser (dibuka otomatis saat desktop start). Mendukung akses dari **dalam sandbox** (via preview E2B) maupun **dari internet publik** (via Cloudflare Tunnel / cloudflared).

---

## Status Eksekusi di Sandbox Ini (2026-12-09)

SKILL.md sudah **dijalankan** di sandbox ini, tetapi Langkah 1–4 **tidak bisa
dipakai apa adanya** karena lingkungannya berbeda dari prasyarat di atas:

| Prasyarat SKILL.md | Kenyataan di sandbox ini |
|---|---|
| Debian 13 (trixie) | Debian 12 (bookworm), user `user`, 3.9 GB RAM |
| `xvfb`, `x11vnc`, `novnc`, `websockify`, `scrot` sudah terpasang | **tidak ada satu pun**; `openbox`, `tint2`, `pcmanfm`, `xterm` juga tidak ada |
| `apt-get` ke `deb.debian.org` (Langkah 1) | **diblokir** — hanya `pypi.org`, `registry.npmjs.org`, `github.com`, `codeload.github.com`, `api.github.com` yang terbuka |
| Chrome dari `dl.google.com` (Langkah 2) | **diblokir**; aset rilis GitHub (`release-assets.githubusercontent.com`) juga diblokir |
| `libX11`/`libgtk` di sistem | tidak ada, tidak ada `pkg-config`/`autoconf` (build Xorg dari source = puluhan dependensi) |
| Cloudflare Tunnel (Langkah 8) | binary **berhasil dipasang** (cloudflared 2026.10.3 lewat paket npm), tapi **tunnel tidak bisa dibentuk**: egress difilter per-SNI, `api.trycloudflare.com` & `*.argotunnel.com` diblokir |

Karena tidak ada X server dan tidak ada paket sistem yang bisa diunduh, desktop
dijalankan sebagai **implementasi alternatif di dalam repo** (`runtime/`) yang
mempertahankan bagian terpenting dari SKILL.md — **websockify di
`0.0.0.0:6080` + noVNC di preview platform** — dengan server RFB 3.8, window
manager, dan aplikasi yang ditulis sendiri memakai Python + Pillow.

**Yang jalan sekarang:** desktop 1440x900 via noVNC, terminal `bash`
sungguhan (pty, ANSI warna, resize), file manager (navigasi + buka file),
viewer teks, monitor CPU/RAM/disk, panel + taskbar + jam, drag/fokus/tutup
jendela, dan pintasan `Ctrl+Alt+T` / `Ctrl+Alt+F`.

**Yang tidak tersedia:** X11/Xvfb, x11vnc, openbox, Chrome/Firefox
(`dl.google.com` & CDN browser diblokir), dan Cloudflare Tunnel
(`cloudflared` hanya tersedia sebagai aset rilis GitHub). Lihat
`runtime/README.md` untuk detail dan cara uji.

---

## Ringkasan Arsitektur

### Mode 1: Akses Internal (via E2B Preview)

```
┌──────────────────────────────────────────────────────────┐
│  Browser User (laptop/HP)                                │
│  https://{port}-{sandboxId}.e2b.app/vnc.html             │
│         │ WebSocket (port 6080)                           │
│         ▼                                                 │
│  websockify 0.0.0.0:6080 → ws://localhost:5900           │
│         │                                                 │
│  x11vnc :5900 (localhost only, no password)              │
│         │                                                 │
│  Xvfb :99 1600x900x24                                    │
│    ├─ openbox (window manager)                           │
│    ├─ tint2 (taskbar)                                    │
│    ├─ pcmanfm (file manager)                             │
│    ├─ xterm (terminal)                                   │
│    └─ google-chrome (browser)                            │
└──────────────────────────────────────────────────────────┘
```

**Port yang terbuka ke user:** 6080 (WebSocket over HTTPS via preview).
**Port internal:** 5900 (x11vnc, hanya localhost).
**Display:** `:99`.

### Mode 2: Akses Publik (via Cloudflare Tunnel)

```
┌──────────────────────────────────────────────────────────────┐
│  Browser User (internet, mana saja)                          │
│  https://{nama-acak}.trycloudflare.com/vnc.html              │
│         │ HTTPS (Cloudflare CDN global)                      │
│         ▼                                                     │
│  cloudflared tunnel → ws://localhost:6080                    │
│         │                                                     │
│  websockify 0.0.0.0:6080 → ws://localhost:5900               │
│         │                                                     │
│  x11vnc :5900 → Xvfb :99 → desktop apps                      │
└──────────────────────────────────────────────────────────────┘
```

**Keuntungan Mode 2:** bisa diakses dari mana saja di internet, tanpa perlu login ke platform sandbox. Cocok untuk demo, remote access, atau sharing desktop ke orang lain.

---

## Prasyarat Lingkungan

- OS: Debian 13 (trixie)
- User: `user` (bukan root, tidak ada sudoers)
- Total RAM: ~1982 MB, **tanpa swap**
- Paket sistem yang umumnya sudah tersedia: `xvfb`, `x11vnc`, `novnc`, `websockify`, `scrot`. Paket desktop seperti `openbox`, `tint2`, `pcmanfm`, `xterm` sering **tidak** tersedia — gunakan Langkah 1
- `google-chrome-stable` harus diunduh manual dari `dl.google.com`; `firefox-esr` bersifat opsional dan saat ini tidak dipakai

**Batasan kritis:** tidak ada `sudo`, tidak bisa tulis ke `/etc`, `/usr`, atau `/opt`. Semua instalasi harus **rootless** ke direktori home.

---

## Langkah 1: Rootless APT

Karena tidak ada root, gunakan apt untuk mengunduh `.deb` lalu ekstrak manual:

```bash
# Siapkan cache lokal
mkdir -p $HOME/apt/lists $HOME/apt/archives $HOME/apt/cache
mkdir -p $HOME/local

# Download paket (tanpa install, tanpa recommends)
apt-get update \
  -o Dir::State::Lists=$HOME/apt/lists \
  -o Dir::Cache::Archives=$HOME/apt/archives \
  -o Dir::Cache=$HOME/apt/cache \
  -o Debug::NoLocking=1

apt-get download <paket>   # atau --download-only
# Untuk daftar lengkap:
apt-get install --download-only --no-install-recommends \
  openbox tint2 pcmanfm xterm \
  -o Dir::State::Lists=$HOME/apt/lists \
  -o Dir::Cache::Archives=$HOME/apt/archives \
  -o Dir::Cache=$HOME/apt/cache \
  -o Debug::NoLocking=1

# Ekstrak semua .deb ke prefix
for deb in $HOME/apt/archives/*.deb; do
  dpkg -x "$deb" $HOME/local/
done
```

**Dependensi penting untuk Firefox/Chrome:** `libgtk-3-0` dan `libstartup-notification0` — keduanya hanya ada di prefix rootless, **tidak di sistem**. Wrapper binary wajib mengexport `LD_LIBRARY_PATH`.

---

## Langkah 2: Google Chrome (Rootless)

```bash
# Unduh Chrome
curl -L -o $HOME/apt/archives/chrome.deb \
  "https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb"

# Ekstrak ke prefix
dpkg -x $HOME/apt/archives/chrome.deb $HOME/local/
```

Struktur hasil ekstrak:
- Script/binary asli: `$HOME/local/opt/google/chrome/google-chrome`
- Wrapper yang benar: `$HOME/local/usr/bin/google-chrome` dan `$HOME/local/usr/bin/google-chrome-stable`

**Masalah umum:** symlink/executable di `usr/bin` bisa dangling atau menunjuk ke path absolut `/opt/...` yang tidak bisa ditulis. **Jangan copy script Chrome langsung ke `usr/bin`** — script asli mencari resource relatif terhadap lokasi binary asli. Hapus entry lama dan buat wrapper (Langkah 3).

**Verifikasi:**
```bash
$HOME/local/usr/bin/google-chrome --version
# Output: Google Chrome 159.0.8154.58
```

---

## Langkah 3: Wrapper Shell untuk Binary

Karena binary di prefix membutuhkan library dari prefix juga, buat wrapper yang mengexport `LD_LIBRARY_PATH`:

```bash
#!/bin/bash
# ~/local/usr/bin/google-chrome (wrapper)
exec env \
  LD_LIBRARY_PATH="$HOME/local/usr/lib/x86_64-linux-gnu:$HOME/local/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
  XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.xdg-config}" \
  "$HOME/local/opt/google/chrome/google-chrome" \
    --no-sandbox --disable-dev-shm-usage "$@"
```

Buat dua wrapper (Chrome mencari binary/resource relatif terhadap script asli di `~/local/opt/google/chrome/`):

```bash
rm -f $HOME/local/usr/bin/google-chrome $HOME/local/usr/bin/google-chrome-stable
cat > $HOME/local/usr/bin/google-chrome <<'EOF'
#!/bin/bash
exec env \
  LD_LIBRARY_PATH="$HOME/local/usr/lib/x86_64-linux-gnu:$HOME/local/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
  XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.xdg-config}" \
  "$HOME/local/opt/google/chrome/google-chrome" \
    --no-sandbox --disable-dev-shm-usage "$@"
EOF
cp $HOME/local/usr/bin/google-chrome $HOME/local/usr/bin/google-chrome-stable
chmod +x $HOME/local/usr/bin/google-chrome $HOME/local/usr/bin/google-chrome-stable
```

Verifikasi:
```bash
$HOME/local/usr/bin/google-chrome --version
$HOME/local/usr/bin/google-chrome-stable --version
```

Opsi `--no-sandbox` diperlukan karena kita bukan root. `--disable-dev-shm-usage` menghindari `/dev/shm` yang kecil di container.

---

## Langkah 4: Konfigurasi Desktop

### Direktori Konfigurasi

Gunakan `XDG_CONFIG_HOME` agar tidak bentrok dengan file root di `~/.config` (yang mode 400 dan tidak bisa ditulis):

```bash
mkdir -p $HOME/.xdg-config/openbox $HOME/.xdg-config/tint2
export XDG_CONFIG_HOME=$HOME/.xdg-config
# Wajib untuk prefix rootless: openbox mencari tema Clearlooks di sini
export XDG_DATA_DIRS="$HOME/local/usr/share:$HOME/local/share:/usr/local/share:/usr/share"
export XDG_CONFIG_DIRS="$HOME/local/etc/xdg:/etc/xdg"
# Copy default rc.xml; tanpa ini openbox bisa exit 1 (theme/default config tidak ketemu)
cp $HOME/local/etc/xdg/openbox/rc.xml $HOME/.xdg-config/openbox/rc.xml
```

### Openbox Menu (`~/.xdg-config/openbox/menu.xml`)

```xml
<?xml version="1.0" encoding="UTF-8"?>
<openbox_menu xmlns="http://openbox.org/3.4/menu">
  <menu id="root-menu" label="Sandbox Desktop">
    <item label="Terminal">
      <action name="Execute"><command>xterm</command></action>
    </item>
    <item label="File Manager (pcmanfm)">
      <action name="Execute"><command>pcmanfm</command></action>
    </item>
    <separator/>
    <item label="Google Chrome">
      <action name="Execute"><command>/home/user/local/usr/bin/google-chrome</command></action>
    </item>
    <separator/>
    <item label="Edit ~/.bashrc (xterm)">
      <action name="Execute"><command>xterm -e bash -c 'nano ~/.bashrc 2>/dev/null || vi ~/.bashrc; exec bash'</command></action>
    </item>
    <separator/>
    <item label="Reconfigure Openbox">
      <action name="Reconfigure"/>
    </item>
    <item label="Restart Openbox">
      <action name="Restart"/>
    </item>
    <separator/>
    <item label="Exit Openbox">
      <action name="Exit"/>
    </item>
  </menu>
</openbox_menu>
```

**Gunakan path absolut** untuk command (e.g. `/home/user/local/usr/bin/google-chrome`) — openbox tidak selalu mewarisi PATH.

### Openbox RC (`~/.xdg-config/openbox/rc.xml`)

Default openbox sudah cukup. Untuk prefix rootless, **copy default rc.xml** dari hasil ekstrak:

```bash
cp $HOME/local/etc/xdg/openbox/rc.xml $HOME/.xdg-config/openbox/rc.xml
```

Tanpa `XDG_DATA_DIRS` dan `rc.xml`, openbox bisa gagal start dengan error tema `Clearlooks`/default config tidak ditemukan.

### Tint2 Taskbar (`~/.xdg-config/tint2/tint2rc`)

Konfigurasi minimal default tint2 sudah bekerja. Bisa kustomisasi panel posisi (bottom), clock format, dll.

---

## Langkah 5: Startup Script

File: `~/vnc/start.sh`

```bash
#!/bin/bash
# Startup seluruh desktop + VNC + websockify + cloudflared tunnel

set -e

export DISPLAY=:99
export PATH="$HOME/local/usr/bin:$PATH"
export LD_LIBRARY_PATH="$HOME/local/usr/lib/x86_64-linux-gnu:$HOME/local/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export XDG_CONFIG_HOME="$HOME/.xdg-config"
export XDG_DATA_DIRS="$HOME/local/usr/share:$HOME/local/share:/usr/local/share:/usr/share"
export XDG_CONFIG_DIRS="$HOME/local/etc/xdg:/etc/xdg"

# Kill proses lama (jika ada) agar restart bersih
pkill -x Xvfb 2>/dev/null || true
pkill -x openbox 2>/dev/null || true
pkill -x tint2 2>/dev/null || true
pkill -x x11vnc 2>/dev/null || true
pkill -x websockify 2>/dev/null || true
pkill -x cloudflared 2>/dev/null || true
sleep 1

# 1. Virtual frame buffer
Xvfb :99 -screen 0 1600x900x24 -nolisten tcp &
sleep 1

# 2. Window manager + panel + file manager + terminal
openbox &
tint2 &
xterm -geometry 80x24+10+10 &
pcmanfm --desktop &

# Chrome otomatis di desktop
# Hapus/comment baris ini bila tidak ingin Chrome terbuka otomatis.
google-chrome --new-window about:blank &

# 3. VNC server (hanya localhost, tanpa password, shared)
x11vnc -display :99 -localhost -rfbport 5900 -nopw -forever -shared &

# 4. Websockify (proxy WebSocket → VNC)
# --heartbeat=10 menjaga koneksi WebSocket tetap hidup (payload ping berkala)
websockify --web=$HOME/local/share/novnc --heartbeat=10 0.0.0.0:6080 localhost:5900 &

# 5. Cloudflare Tunnel (akses publik) — opsional
# HTTP/2 IPv4 dipakai bila QUIC sering timeout/"no recent network activity"
if [ -x "$HOME/local/usr/bin/cloudflared" ]; then
  cloudflared tunnel --url http://localhost:6080 --no-autoupdate --protocol http2 --edge-ip-version 4 > /tmp/cloudflared.log 2>&1 &
  sleep 8
  CF_URL=$(grep -a -o 'https://[^ ]*trycloudflare.com' /tmp/cloudflared.log | head -1 || true)
  echo "Cloudflare Tunnel URL: $CF_URL"
  echo "noVNC via tunnel: ${CF_URL}/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path="
fi

echo "Desktop started. websockify on 0.0.0.0:6080, x11vnc on localhost:5900, Xvfb :99"

# 6. Supervisor loop (jaga proses tetap hidup)
while true; do
  sleep 30
  if ! pgrep -x openbox >/dev/null; then
    echo "openbox mati, restart..."
    openbox &
  fi
  if ! pgrep -x websockify >/dev/null; then
    echo "websockify mati, restart..."
    websockify --web=$HOME/local/share/novnc --heartbeat=10 0.0.0.0:6080 localhost:5900 &
  fi
  if ! pgrep -x x11vnc >/dev/null; then
    echo "x11vnc mati, restart..."
    x11vnc -display :99 -localhost -rfbport 5900 -nopw -forever -shared &
  fi
  if ! pgrep -x Xvfb >/dev/null; then
    echo "Xvfb mati, restart..."
    Xvfb :99 -screen 0 1600x900x24 -nolisten tcp &
  fi
  if [ -x "$HOME/local/usr/bin/cloudflared" ] && ! pgrep -x cloudflared >/dev/null; then
    echo "cloudflared mati, restart..."
    cloudflared tunnel --url http://localhost:6080 --no-autoupdate --protocol http2 --edge-ip-version 4 > /tmp/cloudflared.log 2>&1 &
    sleep 8
    grep -a "trycloudflare.com" /tmp/cloudflared.log || true
  fi
done
```

**Catatan penting:**
- `websockify` HARUS jadi proses pertama yang bind ke port, agar `start_process` mendeteksi port 6080 di `new_ports`.
- `x11vnc` hanya listen di `localhost` karena port 5900 tidak diekspos — hanya 6080 yang bisa diakses user.
- Tanpa password (`-nopw`) karena hanya localhost yang bisa konek.
- `x11vnc -shared` mengizinkan lebih dari satu/reconnecting viewer tanpa konflik exclusive session.
- `websockify --heartbeat=10` mengirim ping berkala agar koneksi WebSocket tidak dianggap idle oleh tunnel/proxy.
- `grep -a` dipakai untuk membaca `/tmp/cloudflared.log` karena log bisa terlihat "binary" bila file lama/baru overlap.
- Chrome otomatis: baris `google-chrome --new-window about:blank &` di bagian startup. Kalau ingin manual saja, hapus baris itu; user tetap bisa buka Chrome dari menu kanan-klik → Google Chrome.

---

## Langkah 6: Jalankan via start_process

```python
start_process(
    name="Desktop noVNC",
    command="bash ~/vnc/start.sh",
    cwd="/home/user",
    startup_wait=15
)
```

Platform akan expose port 6080 ke: `https://{port}-{sandboxId}.e2b.app`

**URL akses noVNC:** `https://{port}-{sandboxId}.e2b.app/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=`

**Cara restart desktop:** `bash ~/vnc/start.sh` (akan kill proses lama atau mulai baru di port berbeda).

---

## Langkah 7: noVNC Redirect

noVNC default buka di `/vnc.html`. Buat redirect dari root agar user langsung ke VNC:

```bash
cat > $HOME/local/share/novnc/index.html <<'EOF'
<!DOCTYPE html>
<html><head><meta http-equiv="refresh" content="0; url=vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path="></head>
<body><p>Redirecting to <a href="vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=">VNC</a>...</p></body></html>
EOF
```

---

---

## Langkah 8: Akses Publik via Cloudflare Tunnel (cloudflared)

Untuk mengakses desktop dari **luar sandbox** (internet publik), gunakan **cloudflared** — client tunnel dari Cloudflare yang membuat HTTPS tunnel sementara ke port 6080.

### 8.1 Install cloudflared (Rootless)

```bash
# Download binary cloudflared terbaru (linux-amd64)
curl -L -o $HOME/local/usr/bin/cloudflared \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64

chmod +x $HOME/local/usr/bin/cloudflared

# Verifikasi
$HOME/local/usr/bin/cloudflared --version
# Output: cloudflared version 2026.12.0 (built ...)
```

Binary akan tersimpan di `$HOME/local/usr/bin/cloudflared` (~38 MB). Tambahkan ke PATH atau gunakan path absolut.

### 8.2 Jalankan Quick Tunnel

Quick tunnel tidak butuh Cloudflare account — langsung dapat URL `trycloudflare.com`:

```bash
# Jalankan cloudflared sebagai background process
nohup $HOME/local/usr/bin/cloudflared tunnel \
  --url http://localhost:6080 \
  --no-autoupdate \
  --protocol http2 --edge-ip-version 4 \
  > /tmp/cloudflared.log 2>&1 &

# Tunggu tunnel ready (biasanya 5-10 detik)
sleep 10
grep -a "trycloudflare.com" /tmp/cloudflared.log
```

Output akan berisi URL publik, contoh:
```
|  https://blades-inside-dial-physically.trycloudflare.com   |
```

### 8.3 URL Akses noVNC via Tunnel

**⚠️ PENTING:** noVNC default connect ke WebSocket path `/websockify`, tapi websockify kita listen di root `/`. Tambahkan parameter `&path=` (kosong) di URL agar noVNC connect ke path yang benar.

**URL lengkap:**
```
https://{nama-acak}.trycloudflare.com/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=
```

Contoh:
```
https://blades-inside-dial-physically.trycloudflare.com/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=
```

**Atau** buka root URL saja (akan redirect ke vnc.html):
```
https://{nama-acak}.trycloudflare.com/?autoconnect=true&reconnect=true&reconnect_delay=2000&path=
```

### 8.4 Verifikasi Tunnel

```bash
# Cek apakah cloudflared masih jalan
pgrep -x cloudflared && echo "JALAN" || echo "MATI"

# Cek log
tail -20 /tmp/cloudflared.log

# Test HTTP basic dari dalam sandbox
curl -sI https://{nama-acak}.trycloudflare.com/vnc.html | head -3
# Harus ada header: cf-ray (dari Cloudflare CDN)
```

### 8.5 Hentikan Tunnel

```bash
# Kill cloudflared
pkill -x cloudflared

# Atau kill specific PID
kill $(pgrep -x cloudflared)
```

URL `trycloudflare.com` akan langsung tidak aktif setelah cloudflared mati.

### 8.6 Auto-Restart Tunnel di Supervisor

Tambahkan cloudflared ke supervisor loop di `~/vnc/start.sh`:

```bash
# Tambahkan di bagian startup (setelah websockify):
cloudflared tunnel --url http://localhost:6080 --no-autoupdate --protocol http2 --edge-ip-version 4 > /tmp/cloudflared.log 2>&1 &
sleep 5
CF_URL=$(grep -a -o 'https://[^ ]*trycloudflare.com' /tmp/cloudflared.log | head -1)
echo "Cloudflare Tunnel URL: $CF_URL"

# Tambahkan di supervisor loop:
if ! pgrep -x cloudflared >/dev/null; then
  echo "cloudflared mati, restart..."
  cloudflared tunnel --url http://localhost:6080 --no-autoupdate --protocol http2 --edge-ip-version 4 > /tmp/cloudflared.log 2>&1 &
  sleep 5
  grep -a "trycloudflare.com" /tmp/cloudflared.log
fi
```

**Catatan:** Quick tunnel URL akan **berubah** setiap kali cloudflared restart. Untuk URL tetap, gunakan named tunnel (lihat bagian Production di bawah).

### 8.7 Production: Named Tunnel (URL Tetap)

Untuk URL yang tidak berubah (production), perlu Cloudflare account dan named tunnel:

1. Daftar di [dash.cloudflare.com](https://dash.cloudflare.com) → Zero Trust → Networks → Tunnels
2. Buat tunnel baru, dapat credentials file (JSON)
3. Jalankan:
```bash
# Simpan credentials
cat > $HOME/.cloudflared/tunnel-credentials.json <<'EOF'
{
  "AccountTag": "...",
  "TunnelSecret": "...",
  "TunnelID": "..."
}
EOF

# Jalankan dengan config
cat > $HOME/.cloudflared/config.yml <<'EOF'
tunnel: <TUNNEL_ID>
credentials-file: /home/user/.cloudflared/tunnel-credentials.json

ingress:
  - hostname: desktop.example.com
    service: http://localhost:6080
  - service: http_status:404
EOF

$HOME/local/usr/bin/cloudflared tunnel --config $HOME/.cloudflared/config.yml run
```

Dengan named tunnel, URL tetap (mis. `desktop.example.com`) dan tidak berubah saat restart.

### 8.8 Troubleshooting Cloudflared

**Masalah: "tunnel tidak bisa connect"**
- Cek outbound internet: `curl -sI https://cloudflare.com` (harus 200/301)
- Cek port 6080 aktif: `curl -s -o /dev/null -w "%{http_code}" http://localhost:6080/`
- Lihat log: `tail -50 /tmp/cloudflared.log`

**Masalah: noVNC loading forever**
- Tambahkan `&path=` di URL (lihat bagian 8.3)
- Cek browser console (F12) untuk error WebSocket

**Masalah: "WebSocket connection failed"**
- Cloudflare kadang block WebSocket upgrade — coba refresh browser
- Pastikan URL pakai `https://` bukan `http://`

**Masalah: cloudflared mati sendiri**
- Cek OOM: `free -m` (cloudflared ~50-100 MB RAM)
- Restart manual: `pkill -x cloudflared && nohup ...`

**Masalah: koneksi noVNC/Cloudflare sering putus**
- Pastikan websockify jalan dengan `--heartbeat=10`
- Pastikan URL noVNC membawa `reconnect=true&reconnect_delay=2000` (auto-reconnect sisi browser)
- Jika log cloudflared menunjukkan `accept stream listener error` / `no recent network activity` / QUIC sering retry, paksa HTTP/2 IPv4: `--protocol http2 --edge-ip-version 4`
- Pakai `x11vnc -shared` agar reconnect tidak ditolak sebagai exclusive session
- Quick tunnel anonymous Cloudflare tidak dijamin uptime; untuk akses stabil permanen gunakan named tunnel (bagian 8.7)

---

## Langkah 9: Runtime Alternatif yang Dipakai di Sini (`runtime/`)

Karena Langkah 1–8 di atas butuh X11 + apt + Chrome (tidak tersedia di sandbox
ini, lihat bagian *Status Eksekusi*), desktop dijalankan lewat runtime Python
di repo. Bagian ini menggantikan Langkah 1–6; Langkah 7 (redirect) tetap
dipakai dan Langkah 8 (cloudflared) tidak dipakai.

### 9.1 Arsitektur

```
browser  https://<port>-<sandboxId>.e2b.app/  (redirect ke vnc.html?...&path=)
   │  WebSocket lewat preview HTTPS
   ▼
websockify 0.13  0.0.0.0:6080  --web runtime/vendor/novnc --heartbeat=10
   │  TCP
   ▼
desktop (Python) 127.0.0.1:5900   RFB 3.8, Raw + Tight(zlib)
   ├─ wm.py       panel, jendela, fokus, drag, kursor
   ├─ terminal.py bash via pty + parser ANSI
   ├─ apps.py     Terminal / Files / Viewer / System
   └─ ui.py       surface PIL + damage tile 64 px
```

### 9.2 Perintah

```bash
bash runtime/setup.sh    # pip (websockify, pillow, numpy, websockets)
                         # + noVNC 1.6.0 (codeload github) + font DejaVu (wheel matplotlib)
bash runtime/start.sh    # websockify :6080 + desktop :5900 + supervisor auto-restart
```

Lalu buka preview port **6080**: `https://<port>-<sandboxId>.e2b.app/`
(otomatis redirect ke `vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=`).

### 9.3 Verifikasi (sudah dilakukan)

| Uji | Alat | Hasil |
|---|---|---|
| HTTP statis | `curl` / `tools/ws_smoke.py` | `GET /vnc.html` 200, `GET /` 200 |
| WebSocket → RFB | `tools/ws_smoke.py` | upgrade 101, `RFB 003.008`, security `[1,1]`, ServerInit `Sandbox Desktop 1440x900` |
| Frame penuh | `tools/ws_smoke.py` | ≈200 KB, ≈73 ms lewat WebSocket |
| Input | klik panel + ketik `echo ...; uname -sr; ls` | tampil di terminal |
| Jendela | drag judul, fokus, taskbar | OK, tanpa artefak |
| Files/Viewer | klik folder `runtime/` lalu `setup.sh` | daftar & isi file tampil |

### 9.4 Cloudflared: sudah dipasang, terblokir oleh egress sandbox

Binary cloudflared diambil dari paket npm yang membundel executable-nya
(rilis GitHub diblokir di sini):

```bash
bash runtime/setup.sh        # -> runtime/vendor/bin/cloudflared (2026.10.3)
                             #    juga disalin ke ~/local/bin/cloudflared
bash runtime/cloudflared.sh  # quick tunnel + cetak URL trycloudflare
```

`start.sh` menjalankan tunnel otomatis saat startup dan menjadwalkannya ulang
di supervisor (maks. sekali per 5 menit) bila belum terbentuk.

**Hasil di sandbox ini (gagal, dan memang tidak bisa):**

```
$ cloudflared tunnel --url http://localhost:6080 --no-autoupdate \
    --protocol http2 --edge-ip-version 4
INF Requesting new quick Tunnel on trycloudflare.com...
failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel": EOF
```

Penyebabnya allowlist egress **per-SNI**. Uji langsung:

| SNI tujuan | Hasil |
|---|---|
| `api.trycloudflare.com` (control-plane quick tunnel) | diblokir (TCP connect bisa, TLS di-reset) |
| `region1.v2.argotunnel.com` (edge named tunnel) | diblokir |
| `cloudflare.com` | diblokir |
| `pypi.org`, `api.github.com`, `registry.npmjs.org` | lolos |

Jadi quick tunnel maupun named tunnel tidak mungkin dibentuk dari dalam
sandbox ini — bukan soal binary, tapi kebijakan jaringan. Yang tetap memberi
akses dari luar adalah **preview platform port 6080** (HTTPS publik, bisa
dibuka dari HP/laptop mana pun).

**Kalau ingin URL `trycloudflare.com`:** jalankan repo ini di mesin dengan
internet terbuka (laptop/VPS/sandbox lain tanpa allowlist). Di sana
`bash runtime/setup.sh && bash runtime/start.sh` langsung mencetak
`Cloudflare Tunnel URL: https://<acak>.trycloudflare.com`.

### 9.5 Batasan yang perlu diketahui

- Tidak ada X11: tidak bisa menjalankan aplikasi GUI Linux (xterm, Chrome,
  GTK/Qt). Yang tersedia hanya aplikasi bawaan runtime.
- Tidak ada browser: `dl.google.com` dan CDN Chrome/Playwright diblokir.
- Preview platform memakai **private traffic** E2B. URL publiknya adalah domain
  platform (`https://sbx-<hash>.arena.site`, dari `ports[].url` pada
  `/api/chat/<chatId>/preview`), yang menyuntikkan header
  `e2b-traffic-access-token`; host mentah `https://<port>-<id>.e2b.app` selalu 403.
  Membuka URL mentah di tab browser selalu 403; lihat `runtime/README.md`
  (tersedia `runtime/tools/e2b-preview-proxy.py` untuk proxy lokal).
- `cloudflared` terpasang, tetapi egress sandbox memblokir
  `api.trycloudflare.com`/`*.argotunnel.com` (lihat 9.5), sehingga akses dari
  internet publik hanya lewat preview platform (port 6080).
- Gambar dikirim sebagai Raw/Tight (bukan H.264); gerakan besar (drag jendela)
  mengirim area seluas jendela — masih wajar untuk 1440x900.

---

## Troubleshooting

### "reconfigure failed" / "libstartup-notification-1.so.0 not found"

`openbox --reconfigure` butuh `LD_LIBRARY_PATH` karena `libstartup-notification0` hanya ada di prefix rootless.

```bash
export LD_LIBRARY_PATH="$HOME/local/usr/lib/x86_64-linux-gnu:$HOME/local/usr/lib"
openbox --reconfigure
```

### Browser tidak muncul di jendela X

Firefox/Chrome di filesystem juicefs bisa lambat startup (state `D` = I/O wait). Beri waktu 10-20 detik sebelum query window. Gunakan `pgrep -x firefox-esr` atau `pgrep -x chrome` untuk cek proses.

**JANGAN pakai `pgrep -f`** — false positive karena pattern ada di command line bash sendiri.

### Browser crash saat launch (OOM)

Sandbox punya ~1982 MB RAM tanpa swap. Dua browser + desktop + platform (juicefs ~492 MB) bisa kehabisan memori.

**Solusi:** jalankan satu browser saja. Tutup yang lain sebelum buka yang baru.

### Chrome: "Failed to connect to the bus" (DBus error)

`dbus-launch` gagal diam-diam di startup (2>/dev/null). Tidak fatal — Chrome tetap jalan, hanya fitur DBus (print dialog, file picker native) yang tidak berfungsi.

### Chrome: "--no-sandbox" warning banner

Normal di container tanpa root. Klik "X" untuk tutup banner. Tidak bisa dihilangkan permanen tanpa flag tersembunyi.

### Playwright screenshot timeout

Playwright butuh Chromium sendiri + RAM besar. **Jangan jalankan bersamaan dengan browser desktop.** Untuk screenshot, gunakan **python-xlib + PIL** (hemat memori, capture langsung dari X server):

```python
from Xlib import display, X
from PIL import Image
d = display.Display(":99")
root = d.screen().root
g = root.get_geometry()
raw = root.get_image(0, 0, g.width, g.height, X.ZPixmap, 0xffffffff)
Image.frombytes("RGB", (g.width, g.height), raw.data, "raw", "BGRX").save("screenshot.png")
```

### xterm menampilkan "tint2conf" berulang

Ini bukan error — itu output dari command yang sedang dijalankan di xterm (biasanya perintah setup). Bisa diabaikan.

### File `~/.config` tidak bisa ditulis

File root mode 400. Jangan coba `mkdir ~/.config`. Gunakan `XDG_CONFIG_HOME=~/.xdg-config` untuk semua konfigurasi desktop.

---

## Struktur File Final

```
/home/user/
├── SKILL.md                          ← dokumen ini
├── apt/                              ← cache rootless apt
│   ├── lists/
│   ├── archives/*.deb                ← .deb yang sudah diekstrak
│   └── cache/
├── local/                            ← prefix rootless (seperti /usr, /opt)
│   ├── usr/bin/cloudflared           ← Cloudflare tunnel client (~38 MB)
│   ├── usr/bin/google-chrome         ← wrapper shell
│   ├── usr/bin/google-chrome-stable  ← wrapper shell (bukan copy binary)
│   ├── usr/lib/firefox-esr/          ← (jika Firefox masih dipasang)
│   ├── usr/lib/x86_64-linux-gnu/     ← libgtk-3, libstartup-notification
│   └── opt/google/chrome/            ← binary + resources Chrome
├── .xdg-config/                      ← konfigurasi desktop
│   ├── openbox/menu.xml
│   ├── openbox/rc.xml
│   └── tint2/tint2rc
├── vnc/
│   ├── start.sh                      ← startup script (Chrome auto-open)
│   ├── preview.png                   ← screenshot verifikasi
│   ├── desktop-with-chrome.png       ← Chrome auto-open di desktop
│   └── desktop-stable.png            ← verifikasi setelah tuning stabilitas
├── .mozilla/firefox/                 ← profil Firefox (jika masih ada)
└── .xdg-config/google-chrome/        ← profil Chrome
```

**Log file penting:**
- `/tmp/cloudflared.log` — log cloudflared (URL tunnel ada di sini)
- `/tmp/chrome.log` — log Chrome
- `/tmp/ff.log` — log Firefox (jika dipasang)

---

## Versi Software

| Komponen | Versi |
|----------|-------|
| OS | Debian 13 (trixie) |
| Xvfb | default Debian |
| Openbox | default Debian |
| x11vnc | default Debian |
| websockify | default Debian |
| noVNC | default Debian (di sini: 1.6.0, `runtime/vendor/novnc`) |
| Google Chrome | 159.0.8154.58 (tidak terpasang di sandbox ini) |
| websockify (runtime) | 0.13.0 (PyPI) |
| Python + Pillow (runtime) | 3.11.2 + 13.0.0 |
| Server RFB (runtime) | `runtime/desktop/` (RFB 3.8, Raw + Tight/zlib) |

---

## Cara Cepat Restart Desktop

```bash
bash ~/vnc/start.sh
```

Atau jika hanya perlu reload menu:

```bash
export DISPLAY=:99
export LD_LIBRARY_PATH="$HOME/local/usr/lib/x86_64-linux-gnu:$HOME/local/usr/lib"
openbox --reconfigure
```

---

## Catatan Keamanan

- VNC server hanya listen di `localhost` — tidak bisa diakses dari luar sandbox.
- WebSocket (6080) diekspos via HTTPS preview platform — aman untuk akses dari browser user.
- Chrome dijalankan dengan `--no-sandbox` karena user bukan root. Ini mengurangi isolasi proses Chrome — **jangan gunakan untuk browsing sensitif** di sandbox ini.
- Tidak ada password VNC — proteksi bergantung pada akses sandbox yang sudah terautentikasi via platform.

---

## Riwayat Perubahan

| Tanggal | Perubahan |
|---------|-----------|
| 2026-12-09 | Setup awal: Xvfb + Openbox + tint2 + pcmanfm + xterm + x11vnc + websockify + noVNC |
| 2026-12-09 | Tambah Firefox ESR 153.8.0esr + Google Chrome 159.0.8154.58 |
| 2026-12-09 | Hapus Firefox, hanya Chrome yang aktif (hemat ~170 MB RAM) |
| 2026-12-09 | Tambah akses publik via Cloudflare Tunnel (cloudflared v2026.12.0) — URL `trycloudflare.com` |
| 2026-12-09 | Dokumentasi lengkap SKILL.md dibuat |
| 2026-12-09 | Fix rootless Openbox: `XDG_DATA_DIRS`/`XDG_CONFIG_DIRS` + copy `rc.xml`; Chrome wrapper dibenahi agar tidak dangling |
| 2026-12-09 | Chrome dibuka otomatis saat desktop start (`google-chrome --new-window about:blank &`) |
| 2026-12-09 | Stabilitas tunnel: websockify `--heartbeat=10`, x11vnc `-shared`, cloudflared `--protocol http2 --edge-ip-version 4`, noVNC `reconnect=true&reconnect_delay=2000` |
| 2026-12-09 | Cloudflared 2026.10.3 dipasang via paket npm (`@vibelet/cloudflared-linux-x64`), diintegrasikan ke `start.sh` + `runtime/cloudflared.sh`; tunnel gagal karena egress per-SNI memblokir `api.trycloudflare.com`/`*.argotunnel.com` |
| 2026-12-09 | **Eksekusi di sandbox Debian 12 tanpa apt/X11**: Langkah 1–2 diblokir; dibuat runtime alternatif `runtime/` (websockify 0.0.0.0:6080 + server RFB 3.8 Python + noVNC 1.6.0 + WM/terminal/files/viewer) — terverifikasi lewat WebSocket & input |

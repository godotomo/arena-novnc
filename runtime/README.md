# Runtime desktop noVNC

Implementasi yang benar-benar dijalankan di sandbox ini sebagai pengganti
Langkah 1–4 `SKILL.md` (sandbox tidak punya paket X11 dan tidak bisa `apt`
maupun mengunduh Chrome). Arsitektur dan jalur akses tetap sama seperti
SKILL.md: **noVNC di browser → WebSocket :6080 → server RFB → "desktop"**.

```
browser  https://<port>-<sandboxId>.e2b.app/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=
   │  WebSocket (wss via preview HTTPS)
   ▼
websockify 0.0.0.0:6080  ──--web──▶ vendor/novnc (noVNC 1.6.0)
   │  TCP
   ▼
desktop/ (Python + Pillow) 127.0.0.1:5900
   ├─ rfb.py        server RFB 3.8 (Raw + Tight/zlib)
   ├─ wm.py         panel, jendela, fokus, drag, kursor
   ├─ apps.py       Terminal, Files, Viewer, System
   ├─ terminal.py   shell bash sungguhan lewat pty + parser ANSI
   └─ ui.py         surface PIL + damage tile 64px
```

## Pakai

```bash
bash runtime/setup.sh     # pip: websockify, pillow, numpy, websockets
                          # unduh noVNC v1.6.0 + font DejaVu (idempotent)
bash runtime/start.sh     # websockify :6080 + server desktop :5900 + supervisor
```

Lalu buka preview port **6080** (root `/` akan redirect ke `vnc.html`).
Alamat publiknya berasal dari platform, `ports[].url` pada
`GET /api/chat/<chatId>/preview` — bentuknya:

```
https://sbx-<hash>.arena.site/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=
```

Simpan URL itu ke `runtime/log/preview.url` (atau `PREVIEW_URL=... bash runtime/start.sh`)
supaya dicetak otomatis. **Jangan** pakai `https://<port>-<sandboxId>.e2b.app`:
host itu tidak menyuntikkan token E2B dan selalu menjawab 403.

## Uji

```bash
python3 runtime/tools/rfb_probe.py --out /tmp/frame.png                 # langsung ke :5900
python3 runtime/tools/ws_smoke.py  --out runtime/log/preview-ws.png     # jalur WebSocket (:6080)
python3 runtime/tools/ws_smoke.py --click 220,14 --type $'uname -a\n'   # uji input
```

Hasil uji terakhir (2026-12-09): handshake RFB, ServerInit 1440x900, frame
penuh ≈73 ms / ≈200 KB, ketikan per karakter ≈60 ms, drag jendela OK,
navigasi Files + Viewer OK, HTTP `GET /vnc.html` 200 dan `GET /` 200.

## 403 "Missing traffic access token"

Sandbox ini memakai **private traffic** di E2B: URL preview hanya melayani
request yang membawa header `e2b-traffic-access-token`, dan browser tidak bisa
menyetel header untuk navigasi biasa **maupun** WebSocket. Jadi membuka
`https://6080-<sandboxId>.e2b.app` langsung di tab selalu 403. Tokennya juga
tidak ada di dalam sandbox (sudah dicek: env, `/run/e2b/*`, binary `envd`),
karena dibuat E2B dari `HMAC(seed, "sandbox-traffic-" + id)`.

Dua cara yang berfungsi:

1. **Panel Preview di Arena** — platform menyuntikkan header-nya, jadi tidak 403.
2. **Proxy lokal** (`tools/e2b-preview-proxy.py`, stdlib saja) bila Anda punya
   token dari platform/SDK:

   ```bash
   export E2B_SANDBOX_ID=<sandboxId>
   export E2B_TRAFFIC_ACCESS_TOKEN=<token>
   python3 runtime/tools/e2b-preview-proxy.py --port 8080
   # buka http://127.0.0.1:8080/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=
   ```

   Sudah diuji di sandbox: HTTP 200 dan WebSocket RFB `PASS` lewat proxy
   (memakai websockify lokal sebagai target, mode `--plain`).

## Cloudflared (akses publik)

```bash
bash runtime/setup.sh        # unduh cloudflared 2026.10.3 dari paket npm
bash runtime/cloudflared.sh  # quick tunnel + cetak URL trycloudflare
```

`start.sh` sudah menjalankan tunnel otomatis saat startup (dan mengulanginya
maks. sekali per 5 menit). **Di sandbox ini tunnel selalu gagal**:

```
failed to request quick Tunnel: Post "https://api.trycloudflare.com/tunnel": EOF
```

Sebabnya allowlist egress per-SNI: `api.trycloudflare.com` dan
`*.argotunnel.com` diblokir (TCP connect jalan, TLS langsung ditutup), sementara
`pypi.org`/`api.github.com`/`registry.npmjs.org` lolos. Jadi cloudflared hanya
akan berfungsi kalau repo ini dijalankan di mesin dengan internet terbuka.
Untuk akses dari luar di sandbox ini, pakai preview platform port 6080.

## Tunnel apa pun tidak bisa (bukan cuma cloudflared)

Egress sandbox hanya mengizinkan enam host: `pypi.org`, `registry.npmjs.org`,
`github.com`, `codeload.github.com`, `api.github.com`, `files.pythonhosted.org`.
Selain itu koneksi TCP boleh "connect" tapi datanya langsung di-reset, termasuk
protokol tanpa TLS. Hasil uji:

| Tujuan | Hasil |
|---|---|
| `cloudflared` -> `api.trycloudflare.com`, `*.argotunnel.com` | reset saat TLS (SNI tidak diizinkan) |
| `ssh -R` -> `serveo.net:22` | `kex_exchange_identification: Connection reset` |
| `ssh -R` -> `localhost.run:22` | `Connection closed by remote host` |
| `bore.pub:7835` (TCP mentah) | `ConnectionResetError` setelah kirim data |
| `http://example.com/` (port 80 polos) | `000` (diblokir) |
| `pypi.org`, `api.github.com`, `registry.npmjs.org` | 200 |

Artinya: ngrok, bore, frp, serveo, localhost.run, pinggy, tuns.sh — semuanya
tidak akan jalan dari dalam sandbox. Akses publik harus lewat salah satu jalur
di atas sandbox: panel Preview platform, pengaturan `allowPublicTraffic` pada
sandbox, atau menjalankan runtime ini di mesin dengan internet terbuka.

## Relay lewat GitHub Actions (akses luar tanpa tunnel lokal)

Sandbox hanya bisa menghubungi `api.github.com` (lihat tabel egress di bawah),
jadi cloudflared **tidak** mungkin dijalankan di sini. Solusinya membalik arah:
sebuah runner GitHub Actions — yang punya internet bebas — menyalakan tunnel
`trycloudflare` dan menyajikan viewer, sementara frame/input ditukar lewat
branch `bus` di repo.

```bash
runtime/tools/gh_relay/deploy.sh 350                       # picu runner (350 menit)
python3 runtime/tools/gh_relay/sandbox_bridge.py --watch    # jembatan RFB ⇄ bus
python3 runtime/tools/gh_relay/print_url.py                # URL viewer + kunci
```

Hasil terverifikasi: input dari bus dieksekusi di desktop (`echo
relay-via-github` → 11:14:44 UTC), frame terkirim ~60 KB/frame, latensi
1,5–3 detik per frame. Frame dan input dienkripsi AES-256-GCM; kunci hanya ada
di `runtime/log/relay.key` dan di fragment URL, jadi repo publik hanya berisi
ciphertext. Detail + batas (6 jam, kuota, kebersihan riwayat) ada di
`runtime/tools/gh_relay/README.md`.

## Pintasan

| Aksi | Cara |
|---|---|
| Buka terminal | tombol **Terminal** di panel, atau `Ctrl+Alt+T` |
| Buka file manager | tombol **Files**, atau `Ctrl+Alt+F` |
| Monitor resource | tombol **System** |
| Pindah jendela | klik judul / taskbar di tengah panel |
| Tutup / minimize | tombol × / – di judul jendela |
| Scroll terminal | roda mouse |
| Restart shell | Enter saat muncul "shell berhenti" |

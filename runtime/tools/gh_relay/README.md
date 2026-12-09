# Relay noVNC lewat GitHub Actions

Jalan terakhir untuk membuat desktop bisa dibuka **dari luar**: sandbox hanya
bisa menghubungi `api.github.com` (allowlist egress), jadi GitHub dipakai
sebagai kurir dua arah, dan sebuah runner GitHub Actions bertindak sebagai
server publik + tunnel `cloudflared` (runner punya internet bebas).

```
browser  ──https──▶  trycloudflare  ──▶  runner (ubuntu-latest)
                                          │  ├─ viewer (HTML+JS, dekripsi AES-GCM)
                                          │  ├─ poll  frame.bin   (branch `bus`)
                                          │  └─ tulis in.bin      (branch `bus`)
                                          ▼
                                    api.github.com
                                          ▲
sandbox (tidak punya internet bebas) ─────┘
   sandbox_bridge.py: RFB 127.0.0.1:5900 → JPEG → AES-GCM → frame.bin
                      in.bin → AES-GCM → pointer/key events → server RFB → ack.txt
```

## Kenapa dienkripsi

Repo `godotomo/arena-novnc` **publik** dan token yang tersedia di sandbox tidak
boleh membuat repo privat atau menulis secrets. Frame dan input karenanya
dienkripsi AES-256-GCM dengan kunci yang dibuat di sandbox
(`runtime/log/relay.key`, mode 0600) dan **hanya** muncul di fragment URL
(`#k=…`) yang dibuka browser — fragment tidak pernah dikirim ke server, jadi
runner pun tidak bisa membacanya. Isi branch `bus` hanya ciphertext.

## Menjalankan

```bash
# 1. desktop + websockify harus hidup (runtime/start.sh)
# 2. commit workflow pada branch saat ini, push, lalu picu runner
runtime/tools/gh_relay/deploy.sh 350        # durasi relay dalam menit

# 3. jembatan sandbox  <->  branch bus   (biarkan jalan di background)
python3 runtime/tools/gh_relay/sandbox_bridge.py --watch

# 4. URL viewer + kunci
python3 runtime/tools/gh_relay/print_url.py
```

`print_url.py` menggabungkan `status.json` (URL tunnel dari runner) dengan
`runtime/log/relay.key` menjadi tautan siap buka:

```
https://<kata-acak>.trycloudflare.com/#k=<64 hex>
```

## Batas yang harus diketahui

| Hal | Kenyataan |
| --- | --- |
| Latensi | ~1,5–3 detik per frame (poll GitHub + JPEG). Bukan untuk video. |
| Durasi | Workflow GitHub maksimum 6 jam; `deploy.sh 350` = 350 menit. |
| Kuota | Token sandbox 5000 req/jam (cukup). Runner memakai `GITHUB_TOKEN` 1000 req/jam: frame poll memakai ETag sehingga respons 304 gratis, dan poll berhenti bila tak ada viewer. |
| Ukuran | ~50 KB per frame, maksimum 1 frame/1,6 s saat aktif; saat diam hanya dikirim bila berubah >400 piksel atau tiap 2 menit, jadi repo tidak membengkak cepat. |
| Riwayat | Setiap frame = satu commit di branch `bus`. Bersihkan berkala (lihat di bawah). |
| Keamanan | Siapa pun yang punya URL bisa melihat dan mengetik (kunci ada di URL). Bagikan hanya lewat kanal pribadi; ganti kunci = hapus `runtime/log/relay.key`. |
| Sesi RFB | Server desktop hanya melayani satu klien, jadi preview di dalam chat akan terputus saat jembatan tersambung (dan sebaliknya). |

## Membersihkan riwayat bus

```bash
sha=$(gh api repos/godotomo/arena-novnc/git/refs/heads/main -q .object.sha)
gh api -X PATCH repos/godotomo/arena-novnc/git/refs/heads/bus -f sha=$sha -f force=true
```

## Menghentikan

```bash
gh run list --repo godotomo/arena-novnc --workflow novnc-relay.yml --limit 1 \
  --json databaseId -q '.[0].databaseId' | xargs -I{} gh run cancel {} --repo godotomo/arena-novnc
```

Tunnel `trycloudflare` bersifat sementara: URL berubah setiap kali workflow
dijalankan ulang. Untuk URL tetap, ganti langkah `cloudflared tunnel --url` di
`relay_server.py` dengan named tunnel (`cloudflared tunnel run <nama>` + token
di secrets repo — perlu token GitHub yang boleh menulis secrets).

## Berkas

| Berkas | Peran |
| --- | --- |
| `relay_server.py` | dijalankan di runner: viewer + tunnel + bus (disalin ke `.github/relay/` oleh `deploy.sh`) |
| `novnc-relay.yml` | definisi workflow `workflow_dispatch` |
| `sandbox_bridge.py` | dijalankan di sandbox: RFB ⇄ bus |
| `send_input.py` | uji input tanpa browser (klik/ketik lewat bus) |
| `deploy.sh` | push branch saat ini + picu workflow |

Input dikirim berurutan: runner menunggu `ack.txt` dari bridge sebelum
menulis batch berikutnya. Respons HTTP 202 hanya berarti diterima antrean,
bukan bukti diterapkan di desktop. Input yang belum diproses dapat hilang
saat runner restart; bridge juga bisa mengulang input bila mati di antara
penerapan event dan penyimpanan penanda.

Uji regresi lokal: `node runtime/tools/gh_relay/viewer_selftest.mjs`,
`python3 runtime/tools/gh_relay/relay_selftest.py`, dan
`python3 runtime/tools/gh_relay/e2e_selftest.py`. Uji terakhir menjalankan
server desktop lokal sementara dan memeriksa eksekusi perintah lewat RFB.

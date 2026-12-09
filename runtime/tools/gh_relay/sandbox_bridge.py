#!/usr/bin/env python3
"""Jembatan desktop (sandbox) <-> relay GitHub Actions.

Sandbox tidak punya internet bebas, jadi ia hanya bicara dengan api.github.com:

  * mengambil ``in.bin`` dari branch ``bus`` (input terenkripsi dari browser),
    didekripsi lalu dikirim ke server RFB lokal (127.0.0.1:5900),
  * mengambil frame dari RFB lokal, mengubahnya jadi JPEG, mengenkripsi, lalu
    menulis ``frame.bin`` ke branch yang sama.

Kunci AES dibuat di sini (``runtime/log/relay.key``) dan tidak pernah dikirim
ke GitHub: kunci hanya muncul di fragment URL (``#k=...``) yang dibuka browser.
Isi repo publik karenanya hanya ciphertext.

Contoh:
    python3 runtime/tools/gh_relay/sandbox_bridge.py --watch
"""
import argparse
import base64
import io
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import time
import urllib.error
import zlib
import urllib.request

from PIL import Image, ImageChops

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rfb_probe import Reader, decode  # noqa: E402

from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

API = "https://api.github.com"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KEY_FILE = os.path.join(ROOT, "log", "relay.key")
STATE_FILE = os.path.join(ROOT, "log", "relay.state.json")


def env_token():
    tok = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if tok:
        return tok
    for cmd in (["gh", "auth", "token"]):
        try:
            import subprocess
            return subprocess.run(cmd, capture_output=True, text=True,
                                  timeout=20).stdout.strip()
        except Exception:
            pass
    return ""


class Bus:
    """Klien Contents API minimal untuk branch ``bus``."""

    def __init__(self, repo, branch, token):
        self.repo, self.branch, self.token = repo, branch, token
        self.shas = {}
        self.remaining = 5000

    def _req(self, method, path, data=None, headers=None):
        code, body, _h = self._req_headers(method, path, data, headers)
        return code, body

    def _req_headers(self, method, path, data=None, headers=None):
        hdrs = {"User-Agent": "novnc-sandbox-bridge",
                "Authorization": "Bearer " + self.token,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28"}
        hdrs.update(headers or {})
        if data is not None:
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(API + path, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                self._budget(r.headers)
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as exc:
            self._budget(exc.headers)
            return exc.code, exc.read(), dict(exc.headers or {})
        except Exception as exc:
            return 0, str(exc).encode(), {}

    def _budget(self, headers):
        try:
            self.remaining = int(headers.get("x-ratelimit-remaining"))
        except Exception:
            pass

    def get(self, name, etag=None):
        hdrs = {"Accept": "application/vnd.github.raw"}
        if etag:
            hdrs["If-None-Match"] = etag
        code, body, headers = self._req_headers(
            "GET", "/repos/%s/contents/%s?ref=%s" % (self.repo, name, self.branch), headers=hdrs)
        new_etag = headers.get("Etag") or headers.get("etag") or etag
        return code, body, new_etag

    def put(self, name, blob, message):
        for _ in range(3):
            payload = {"message": message, "branch": self.branch,
                       "content": base64.b64encode(blob).decode()}
            sha = self.shas.get(name)
            if sha:
                payload["sha"] = sha
            code, body = self._req("PUT", "/repos/%s/contents/%s" % (self.repo, name),
                                   json.dumps(payload).encode())
            if code in (200, 201):
                try:
                    self.shas[name] = json.loads(body)["content"]["sha"]
                except Exception:
                    self.shas.pop(name, None)
                return True
            if code in (409, 422):
                c2, meta = self._req("GET", "/repos/%s/contents/%s?ref=%s"
                                     % (self.repo, name, self.branch))
                try:
                    self.shas[name] = json.loads(meta)["sha"]
                except Exception:
                    self.shas.pop(name, None)
                time.sleep(0.4)
                continue
            return False
        return False


class RfbBridge:
    """Klien RFB persisten: kirim input, tarik frame."""

    def __init__(self, host, port, log):
        self.log = log
        self.host, self.port = host, port
        self.sock = None
        self.reader = None
        self.img = None
        self.w = self.h = 0
        self.zs = {}
        self.frames = 0
        self.lock = threading.Lock()
        self.running = False

    def connect(self):
        self.close()
        sock = socket.create_connection((self.host, self.port), timeout=20)
        sock.settimeout(None)
        r = Reader(sock)
        version = r.take(12)
        sock.sendall(b"RFB 003.008\n")
        ntypes = r.u8()
        types = r.take(ntypes)
        if 1 not in types:
            raise RuntimeError("server tidak menawarkan security None")
        sock.sendall(b"\x01")
        if struct.unpack(">I", r.take(4))[0] != 0:
            raise RuntimeError("security result gagal")
        sock.sendall(b"\x01")
        w, h = r.u16(), r.u16()
        r.take(16)
        namelen = r.u32()
        name = r.take(namelen).decode("utf-8", "replace")
        sock.sendall(struct.pack(">BBH", 2, 0, 4) + struct.pack(">iiii", 0, 7, 1, -239))
        sock.sendall(struct.pack(">BBH", 2, 0, 3) + struct.pack(">iii", 7, 1, 0))
        self.sock, self.reader = sock, r
        self.w, self.h = w, h
        self.img = Image.new("RGB", (w, h))
        self.zs = {i: __import__("zlib").decompressobj() for i in range(4)}
        self.log("RFB tersambung: %s %dx%d" % (name, w, h))
        self.running = True
        threading.Thread(target=self._reader_loop, daemon=True).start()
        self.request(full=True)

    def _reader_loop(self):
        while self.running:
            try:
                decode(self.reader, self.w, self.h, self.img, self.zs)
                self.frames += 1
            except Exception as exc:
                if self.running:
                    self.log("pembacaan RFB berhenti:", exc)
                self.running = False
                return

    def request(self, full=False):
        if not self.sock:
            return
        try:
            self.sock.sendall(struct.pack(">BBHHHH", 3, 0 if full else 1,
                                          0, 0, self.w, self.h))
        except Exception:
            self.running = False

    def pointer(self, mask, x, y):
        try:
            self.sock.sendall(struct.pack(">BBHH", 5, mask, x, y))
        except Exception:
            self.running = False

    def key(self, down, keysym):
        try:
            self.sock.sendall(struct.pack(">BBHI", 4, 1 if down else 0, 0, keysym))
        except Exception:
            self.running = False

    def snapshot(self):
        with self.lock:
            return self.img.copy()

    def close(self):
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
        self.sock = None


def diff_score(a, b):
    """Jumlah piksel yang berubah cukup jelas antara dua frame."""
    try:
        d = ImageChops.difference(a, b).convert("L")
        return sum(d.histogram()[24:])
    except Exception:
        return 10 ** 6


def jpeg_bytes(img, quality):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def apply_events(bridge, events):
    """Terapkan event sah; abaikan event rusak tanpa membatalkan batch."""
    applied = []
    for ev in events:
        if not isinstance(ev, list):
            continue
        if (len(ev) == 3 and ev[0] == "k" and type(ev[1]) is int
                and ev[1] in (0, 1) and type(ev[2]) is int and 0 <= ev[2] <= 0xffffffff):
            bridge.key(ev[1], ev[2])
        elif (len(ev) == 4 and ev[0] == "p" and all(type(v) is int for v in ev[1:])
              and 0 <= ev[1] <= 255 and 0 <= ev[2] <= 65535 and 0 <= ev[3] <= 65535):
            bridge.pointer(*ev[1:])
        else:
            continue
        applied.append(ev)
    return applied


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("RELAY_REPO", "godotomo/arena-novnc"))
    ap.add_argument("--branch", default=os.environ.get("RELAY_BRANCH", "bus"))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5900)
    ap.add_argument("--interval", type=float, default=1.6,
                    help="jarak minimal antar frame saat ada input/aktivitas (detik)")
    ap.add_argument("--idle-interval", type=float, default=4.0,
                    help="jarak minimal permintaan frame saat layar diam (detik)")
    ap.add_argument("--threshold", type=int, default=400,
                    help="jumlah piksel berubah agar frame dianggap berubah")
    ap.add_argument("--keepalive", type=float, default=120.0,
                    help="paksa kirim frame tiap N detik walau perubahan kecil")
    ap.add_argument("--quality", type=int, default=62)
    ap.add_argument("--watch", action="store_true", help="tampilkan URL & status terus-menerus")
    args = ap.parse_args()

    def log(*p):
        print(time.strftime("%H:%M:%S"), *p, flush=True)

    token = env_token()
    if not token:
        log("token GitHub tidak ada (GH_TOKEN)")
        return 2
    bus = Bus(args.repo, args.branch, token)

    os.makedirs(os.path.dirname(KEY_FILE), exist_ok=True)
    if os.path.exists(KEY_FILE):
        key_hex = open(KEY_FILE).read().strip()
    else:
        key_hex = os.urandom(32).hex()
        open(KEY_FILE, "w").write(key_hex + "\n")
        os.chmod(KEY_FILE, 0o600)
    gcm = AESGCM(bytes.fromhex(key_hex))

    bridge = RfbBridge(args.host, args.port, log)
    bridge.connect()

    stats = {"puts": 0, "inputs": 0, "bytes": 0, "started": time.time(), "st_at": 0.0}
    last_put = 0.0
    last_req = 0.0
    last_jpeg = b""
    last_img = None
    active_until = 0.0
    in_etag = None
    # jangan ulang input yang sudah pernah diterapkan (in.bin tetap ada di repo)
    in_etag_file = os.path.join(ROOT, "log", "relay.lastinput")
    if os.path.exists(in_etag_file):
        in_etag = open(in_etag_file).read().strip() or None
    err = 0

    while True:
        loops_t0 = time.time()
        try:
            if not bridge.running:
                log("koneksi RFB terputus, menyambung ulang…")
                time.sleep(2)
                bridge.connect()
                continue

            # --- input dari browser ---
            code, body, in_etag = bus.get("in.bin", in_etag)
            if code == 200 and body:
                blob = None
                input_ok = False
                try:
                    if not body.startswith(b"v1:"):
                        raise ValueError("format input tidak didukung")
                    blob = base64.b64decode(body[3:], validate=True)
                    iv, ct = blob[:12], blob[12:]
                    payload = json.loads(gcm.decrypt(iv, ct, None).decode())
                    evs = apply_events(bridge, payload.get("e", []))
                    stats["inputs"] += len(evs)
                    active_until = time.time() + 20
                    nk = sum(1 for e in evs if e[0] == "k" and e[1])
                    np_ = sum(1 for e in evs if e[0] == "p")
                    log("input diterapkan: %d event (%d tombol, %d pointer)"
                        % (len(evs), nk, np_))
                    input_ok = True
                except Exception as exc:
                    log("input tidak bisa diproses (diabaikan):", exc)
                # Konfirmasi juga blob yang tidak sah agar antrean tidak macet.
                digest = hashlib.sha256(blob).hexdigest() if blob is not None else "invalid"
                ack = (("ok:" if input_ok else "bad:") + digest).encode()
                while not bus.put("ack.txt", ack, "konfirmasi input"):
                    log("konfirmasi input gagal; mencoba lagi")
                    time.sleep(2)
                try:
                    open(in_etag_file, "w").write((in_etag or "") + "\n")
                except OSError as exc:
                    log("gagal menyimpan penanda input:", exc)

            # --- frame ke repo ---
            now = time.time()
            active = now < active_until
            interval = args.interval if active else args.idle_interval
            if now - last_req >= interval:
                last_req = now
                bridge.request(full=(stats["puts"] == 0))
                seen = bridge.frames
                t_wait = time.time()
                while time.time() - t_wait < 1.5 and bridge.frames == seen:
                    time.sleep(0.04)
                if bridge.frames != seen:
                    img = bridge.snapshot()
                    score = 10 ** 6 if last_img is None else diff_score(img, last_img)
                    force = (now - last_put) > args.keepalive
                    if (active or score > args.threshold or force) and bus.remaining > 400:
                        data = jpeg_bytes(img, args.quality)
                        if data != last_jpeg:
                            iv = os.urandom(12)
                            blob = iv + gcm.encrypt(iv, data, None)  # nonce || ct+tag
                            if bus.put("frame.bin", blob, "frame %dx%d" % img.size):
                                stats["puts"] += 1
                                stats["bytes"] += len(blob)
                                last_jpeg, last_img, last_put = data, img, now
                                log("frame #%d %dx%d %d B diff=%d (kuota %d)"
                                    % (stats["puts"], img.size[0], img.size[1],
                                       len(blob), score, bus.remaining))
            err = 0
        except Exception as exc:
            err += 1
            log("galat:", exc)
            time.sleep(min(10, err * 2))

        if args.watch and stats["puts"] % 3 == 0 and time.time() - stats.get("st_at", 0) > 10:
            stats["st_at"] = time.time()
            try:
                c, sbody, _e = bus.get("status.json")
                if c == 200:
                    st = json.loads(sbody)
                    open(STATE_FILE, "w").write(json.dumps(
                        {"url": st.get("url", ""), "selftest": st.get("selftest"),
                         "seq": st.get("seq"), "relay_frames": st.get("frames"),
                         "remaining": st.get("remaining"), "note": st.get("note"),
                         "key": key_hex}, indent=1))
            except Exception:
                pass
        time.sleep(max(0.1, 0.7 - (time.time() - loops_t0)))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)

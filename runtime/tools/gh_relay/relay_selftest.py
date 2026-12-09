#!/usr/bin/env python3
"""Uji handler HTTP relay tanpa GitHub/runner.

Menjalankan relay_server.Handler di port lokal lalu memeriksa:
  * POST /i dengan amplop {sha,b64} sah  -> 202 dan byte masuk antrean,
  * POST /i dengan body rusak/terpotong  -> 409 dan antrean tidak tercemar,
  * GET  /  berisi viewer + sidik kunci,
  * GET  /f mengembalikan frame terenkripsi sesuai X-Seq.

    python3 runtime/tools/gh_relay/relay_selftest.py
"""
import base64
import hashlib
import json
import os
import sys
import threading
import urllib.request

os.environ.setdefault("RELAY_REPO", "uji/uji")
os.environ.setdefault("RELAY_TOKEN", "uji")
os.environ.setdefault("RELAY_PORT", "18099")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import relay_server as rs  # noqa: E402

from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

KEY = bytes.fromhex(open(os.path.join(HERE, "..", "..", "log", "relay.key")).read().strip())
BASE = "http://127.0.0.1:18099"


def post(path, data, ctype="application/json"):
    req = urllib.request.Request(BASE + path, data=data, method="POST",
                                 headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=5) as r:
        return r.status, r.read(), dict(r.headers)


def main():
    srv = rs.ThreadingHTTPServer(("127.0.0.1", 18099), rs.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    ok = True
    # 1. envelope sah
    iv = os.urandom(12)
    blob = iv + AESGCM(KEY).encrypt(iv, json.dumps({"e": [["k", 1, 108]]}).encode(), None)
    env = json.dumps({"sha": hashlib.sha256(blob).hexdigest(),
                      "b64": base64.b64encode(blob).decode()}).encode()
    code, _ = post("/i", env)
    print("POST /i sah        :", code)
    ok &= code == 202
    ok &= rs.PENDING and rs.PENDING[-1] == blob
    print("byte masuk antrean :", bool(rs.PENDING) and rs.PENDING[-1] == blob)

    # 2. body terpotong (simulasi transit rusak)
    rs.PENDING.clear()
    cut = env[: len(env) // 2]
    code2, _ = post("/i", cut)
    print("POST /i terpotong  :", code2, "(harus 409)")
    ok &= code2 == 409 and not rs.PENDING

    # 3. sha tidak cocok
    bad = json.loads(env)
    bad["b64"] = base64.b64encode(blob[:-1] + b"\x00").decode()
    code3, _ = post("/i", json.dumps(bad).encode())
    print("POST /i sha salah  :", code3, "(harus 409)")
    ok &= code3 == 409 and not rs.PENDING

    # 4. viewer
    code4, html, _ = get("/")
    txt = html.decode()
    print("GET /              :", code4, "| ada tombol khusus:",
          "keys2" in txt, "| ada input handler:", 'keys.addEventListener("input"' in txt)
    ok &= code4 == 200 and "keys2" in txt and 'keys.addEventListener("input"' in txt

    # 5. frame
    with rs.LOCK:
        rs.STATE["frame"] = b"F" * 100
        rs.STATE["seq"] = 7
    code5, body, h = get("/f?after=0")
    seq = int(h.get("X-Seq") or 0)
    print("GET /f             :", code5, "seq", seq, "byte", len(body))
    ok &= code5 == 200 and seq == 7 and len(body) == 100
    code6, body6, _ = get("/f?after=7")
    print("GET /f (tidak baru):", code6, "byte", len(body6))
    ok &= code6 == 200 and len(body6) == 0

    print("LULUS" if ok else "GAGAL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

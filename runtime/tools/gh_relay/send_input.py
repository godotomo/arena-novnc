#!/usr/bin/env python3
"""Kirim input palsu ke bus relay (uji jembatan tanpa browser).

    python3 runtime/tools/gh_relay/send_input.py --click 700,320 --type 'echo hai\n'

Event dikemas & dienkripsi persis seperti viewer browser, lalu ditulis ke
``in.bin`` di branch ``bus``.
"""
import argparse
import base64
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sandbox_bridge import KEY_FILE, Bus, env_token  # noqa: E402

from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

SPECIAL = {"\n": 0xff0d, "\r": 0xff0d, "\t": 0xff09, "\x1b": 0xff1b, "\x7f": 0xff08}


def events(click, text, wheel=None):
    evs = []
    if click:
        x, y = (int(v) for v in click.split(","))
        evs.append(["p", 1, x, y])
        evs.append(["p", 0, x, y])
    if wheel:
        x, y = (int(v) for v in wheel.split(",")[:2])
        mask = int(wheel.split(",")[2]) if len(wheel.split(",")) > 2 else 16
        evs.append(["p", mask, x, y])
        evs.append(["p", 0, x, y])
    for ch in text or "":
        ks = SPECIAL.get(ch, ord(ch) if ord(ch) < 128 else 0x01000000 + ord(ch))
        evs.append(["k", 1, ks])
        evs.append(["k", 0, ks])
    return evs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("RELAY_REPO", "godotomo/arena-novnc"))
    ap.add_argument("--branch", default="bus")
    ap.add_argument("--click", default=None, help="x,y")
    ap.add_argument("--wheel", default=None, help="x,y,mask")
    ap.add_argument("--type", dest="text", default="")
    args = ap.parse_args()

    key_hex = open(KEY_FILE).read().strip()
    gcm = AESGCM(bytes.fromhex(key_hex))
    evs = events(args.click, args.text, args.wheel)
    iv = os.urandom(12)
    blob = iv + gcm.encrypt(iv, json.dumps({"e": evs}).encode(), None)
    bus = Bus(args.repo, args.branch, env_token())
    ok = bus.put("in.bin", b"v1:" + base64.b64encode(blob), "input uji")
    print("terkirim" if ok else "gagal", len(evs), "event", len(blob), "byte")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

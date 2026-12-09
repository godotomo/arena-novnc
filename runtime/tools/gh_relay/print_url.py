#!/usr/bin/env python3
"""Cetak URL viewer relay (tunnel + kunci) dari status runner.

    python3 runtime/tools/gh_relay/print_url.py [--json]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sandbox_bridge import KEY_FILE, Bus, env_token  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("RELAY_REPO", "godotomo/arena-novnc"))
    ap.add_argument("--branch", default="bus")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(KEY_FILE):
        print("belum ada kunci (%s) — jalankan sandbox_bridge.py dulu" % KEY_FILE)
        return 2
    key = open(KEY_FILE).read().strip()
    bus = Bus(args.repo, args.branch, env_token())
    code, body, _etag = bus.get("status.json")
    if code != 200:
        print("status.json belum ada (relay belum siap): HTTP %s" % code)
        return 1
    st = json.loads(body)
    url = (st.get("url") or "").rstrip("/")
    if st.get("state") == "selesai":
        print("relay sudah berhenti; picu ulang: runtime/tools/gh_relay/deploy.sh 350")
        return 3
    if not url:
        print("URL belum tersedia:", json.dumps(st))
        return 1
    data = {"url": url, "viewer": url + "/#k=" + key, "key": key, "status": st}
    if args.json:
        print(json.dumps(data, indent=1))
    else:
        print("Status :", {k: st.get(k) for k in
                           ("seq", "frames", "input_puts", "remaining", "note", "uptime")})
        print("Viewer :", data["viewer"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

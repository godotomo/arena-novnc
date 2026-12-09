#!/usr/bin/env python3
"""Ambil satu frame desktop dan simpan ke PNG (default runtime/log/shot.png).

Dipakai untuk melihat isi desktop dari chat ketika preview platform tidak bisa
dibuka di tab terpisah.    python3 runtime/tools/shot.py [--out FILE]
"""
import argparse
import os
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import asyncio

import websockets
from PIL import Image

from ws_smoke import WsReader, decode_sync


async def grab(out, host="127.0.0.1", port=6080):
    async with websockets.connect(f"ws://{host}:{port}/", subprotocols=["binary"],
                                 max_size=None) as ws:
        r = WsReader(ws)
        await ws.recv()
        await ws.send(b"RFB 003.008\n")
        await r.need(2); r.take(2)
        await ws.send(b"\x01"); await r.need(4); r.take(4)
        await ws.send(b"\x01")
        await r.need(24)
        w, h = r.u16(), r.u16(); r.take(16); n = r.u32()
        await r.need(n); r.take(n)
        await ws.send(struct_pack_encodings())
        img = Image.new("RGB", (w, h))
        zs = {i: zlib.decompressobj() for i in range(4)}
        await ws.send(struct_pack_request(w, h))
        await r.need(4)
        decode_sync(r, w, h, img, zs)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    img.save(out)
    print(f"{out} ({w}x{h})")


def struct_pack_encodings():
    import struct
    return struct.pack(">BBH", 2, 0, 3) + struct.pack(">iii", 7, 1, 0)


def struct_pack_request(w, h):
    import struct
    return struct.pack(">BBHHHH", 3, 0, 0, 0, w, h)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="runtime/log/shot.png")
    ap.add_argument("--port", type=int, default=6080)
    args = ap.parse_args()
    asyncio.run(grab(args.out, port=args.port))
    return 0


if __name__ == "__main__":
    sys.exit(main())

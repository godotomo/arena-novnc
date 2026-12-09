"""Uji jalur penuh seperti browser: HTTP statis + WebSocket -> websockify -> RFB.

Contoh:  python3 runtime/tools/ws_smoke.py --out runtime/log/preview-ws.png
"""
import argparse
import asyncio
import os
import socket
import struct
import sys
import zlib

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rfb_probe import decode  # noqa: E402

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "6080"))


def http_head(path):
    with socket.create_connection((HOST, PORT), timeout=8) as sock:
        sock.sendall(
            f"GET {path} HTTP/1.1\r\nHost: {HOST}:{PORT}\r\n"
            "Connection: close\r\n\r\n".encode())
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    return data.split(b"\r\n")[0].decode()


class WsReader:
    def __init__(self, ws):
        self.ws = ws
        self.buf = b""

    async def need(self, n):
        while len(self.buf) < n:
            self.buf += await self.ws.recv()

    def take(self, n):
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def u8(self):
        return self.take(1)[0]

    def u16(self):
        return struct.unpack(">H", self.take(2))[0]

    def u32(self):
        return struct.unpack(">I", self.take(4))[0]


def decode_sync(reader, width, height, img, zstreams):
    """Versi sinkron dari decode() yang bekerja di atas buffer WS."""
    msg = reader.u8()
    if msg != 0:
        raise RuntimeError("pesan server tak terduga: %d" % msg)
    reader.u8()
    nrects = reader.u16()
    for _ in range(nrects):
        x, y, w, h = reader.u16(), reader.u16(), reader.u16(), reader.u16()
        enc = struct.unpack(">i", reader.take(4))[0]
        if enc == 0:
            data = reader.take(w * h * 4)
            img.paste(Image.frombytes("RGB", (w, h), data, "raw", "BGRX"), (x, y))
        elif enc == 7:
            ctl = reader.u8()
            if ctl & 0x0F:
                zstreams[ctl & 3] = zlib.decompressobj()
            need = w * h * 3
            if need < 12:
                data = reader.take(need)
            else:
                b = reader.u8()
                length = b & 0x7F
                if b & 0x80:
                    b = reader.u8()
                    length |= (b & 0x7F) << 7
                    if b & 0x80:
                        b = reader.u8()
                        length |= b << 14
                comp = reader.take(length)
                zs = zstreams[0]
                data = zs.decompress(comp)
            img.paste(Image.frombytes("RGB", (w, h), data, "raw", "RGB"), (x, y))
        elif enc == 1:
            sx, sy = reader.u16(), reader.u16()
            img.paste(img.crop((sx, sy, sx + w, sy + h)), (x, y))
        else:
            raise RuntimeError("encoding %d tidak didukung" % enc)


async def main_async(args):
    import websockets
    ok = True
    for path in ("/vnc.html", "/"):
        status = http_head(path)
        print(f"GET {path:<10} -> {status}")
        ok &= "200" in status

    uri = f"ws://{HOST}:{PORT}/"
    async with websockets.connect(uri, subprotocols=["binary"], max_size=None) as ws:
        print("WebSocket   -> terhubung (subprotokol %s)" % ws.subprotocol)
        reader = WsReader(ws)
        version = (await ws.recv())[:12]
        print("versi RFB   ->", version.decode().strip())
        ok &= b"RFB 003.008" in version
        await ws.send(b"RFB 003.008\n")
        await reader.need(2)
        types = reader.take(2)
        print("security    ->", list(types))
        ok &= types == b"\x01\x01"
        await ws.send(b"\x01")
        await reader.need(4)
        ok &= struct.unpack(">I", reader.take(4))[0] == 0
        await ws.send(b"\x01")
        await reader.need(4)
        width, height = reader.u16(), reader.u16()
        reader.take(16)
        name = reader.take(reader.u32()).decode("utf-8", "replace")
        print(f"ServerInit  -> {name} {width}x{height}")
        ok &= (width, height) == (args.width, args.height)

        await ws.send(struct.pack(">BBH", 2, 0, 3) + struct.pack(">iii", 7, 1, 0))

        img = Image.new("RGB", (width, height), (0, 0, 0))
        zstreams = {i: zlib.decompressobj() for i in range(4)}
        await ws.send(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))
        await reader.need(4)
        decode_sync(reader, width, height, img, zstreams)

        if args.click:
            cx, cy = (int(v) for v in args.click.split(","))
            await ws.send(struct.pack(">BBHH", 5, 1, cx, cy))
            await ws.send(struct.pack(">BBHH", 5, 0, cx, cy))
        if args.type:
            for ch in args.type:
                ks = 0xFF0D if ch == "\n" else ord(ch)
                await ws.send(struct.pack(">BBHI", 4, 1, 0, ks))
                await ws.send(struct.pack(">BBHI", 4, 0, 0, ks))
            await ws.send(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))
            await asyncio.sleep(1.2)
            await ws.send(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))
            await reader.need(4)
            decode_sync(reader, width, height, img, zstreams)

        if args.out:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            img.save(args.out)
            print("frame       -> disimpan ke", args.out)

    print("HASIL:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--type", default=None)
    ap.add_argument("--click", default=None)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    args = ap.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())

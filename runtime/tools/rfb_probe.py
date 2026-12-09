"""Klien RFB kecil untuk uji: ambil satu frame dan simpan ke PNG."""
import argparse
import struct
import sys
import zlib

from PIL import Image


class Reader:
    def __init__(self, sock):
        self.sock = sock
        self.buf = b""

    def need(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise EOFError("koneksi tertutup")
            self.buf += chunk

    def take(self, n):
        self.need(n)
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def u8(self):
        return self.take(1)[0]

    def u16(self):
        return struct.unpack(">H", self.take(2))[0]

    def u32(self):
        return struct.unpack(">I", self.take(4))[0]


def decode(reader, width, height, img, zstreams):
    msg = reader.u8()
    if msg != 0:
        raise RuntimeError("pesan server tak terduga: %d" % msg)
    reader.u8()
    nrects = reader.u16()
    for _ in range(nrects):
        x, y, w, h = reader.u16(), reader.u16(), reader.u16(), reader.u16()
        enc = struct.unpack(">i", reader.take(4))[0]
        if enc == 0:  # Raw, 32bpp BGRX
            data = reader.take(w * h * 4)
            img.paste(Image.frombytes("RGB", (w, h), data, "raw", "BGRX"), (x, y))
        elif enc == 7:  # Tight (copy filter saja)
            ctl = reader.u8()
            if ctl & 0x0F:
                zstreams[ctl & 3] = zlib.decompressobj()
            if ctl >> 4:
                raise RuntimeError("filter tight lain tidak didukung uji ini")
            self_needed = w * h * 3
            if self_needed < 12:
                data = reader.take(self_needed)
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
                data = zs.decompress(comp, self_needed)
                while len(data) < self_needed:
                    data += zs.decompress(b"", self_needed - len(data))
            img.paste(Image.frombytes("RGB", (w, h), data, "raw", "RGB"), (x, y))
        elif enc == 1:  # CopyRect
            sx, sy = reader.u16(), reader.u16()
            img.paste(img.crop((sx, sy, sx + w, sy + h)), (x, y))
        else:
            raise RuntimeError("encoding %d tidak didukung uji ini" % enc)


def main():
    import socket

    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5900)
    ap.add_argument("--out", default="frame.png")
    ap.add_argument("--wait", type=float, default=1.5)
    ap.add_argument("--type", default=None,
                    help="teks yang diketik ke desktop sebelum capture")
    ap.add_argument("--click", default=None, help="x,y untuk klik kiri")
    args = ap.parse_args()

    sock = socket.create_connection((args.host, args.port), timeout=10)
    r = Reader(sock)
    version = r.take(12)
    sock.sendall(b"RFB 003.008\n")
    ntypes = r.u8()
    types = r.take(ntypes)
    if 1 not in types:
        raise SystemExit("server tidak menawarkan security None")
    sock.sendall(b"\x01")
    if struct.unpack(">I", r.take(4))[0] != 0:
        raise SystemExit("security result gagal")
    sock.sendall(b"\x01")
    width, height = r.u16(), r.u16()
    r.take(16)  # pixel format
    namelen = r.u32()
    name = r.take(namelen).decode("utf-8", "replace")
    print(f"server: {name} {width}x{height} ({version.decode().strip()})")

    sock.sendall(struct.pack(">BBH", 2, 0, 4) + struct.pack(">iiii", 0, 7, 1, -239))

    def key(keysym, down=True):
        sock.sendall(struct.pack(">BBHI", 4, 1 if down else 0, 0, keysym))

    def press(x, y, mask=1):
        sock.sendall(struct.pack(">BBHH", 5, mask, x, y))

    if args.click:
        cx, cy = (int(v) for v in args.click.split(","))
        press(cx, cy, 1)
        press(cx, cy, 0)

    if args.type:
        for ch in args.type:
            ks = 0xFF0D if ch == "\n" else ord(ch)
            key(ks, True)
            key(ks, False)
    img = Image.new("RGB", (width, height), (0, 0, 0))
    zstreams = {0: zlib.decompressobj(), 1: zlib.decompressobj(),
                2: zlib.decompressobj(), 3: zlib.decompressobj()}

    import time
    deadline = time.time() + args.wait
    frames = 0
    sock.settimeout(max(1.0, args.wait))
    while time.time() < deadline:
        sock.sendall(struct.pack(">BBHHHH", 3, 0, 0, 0, width, height))
        decode(r, width, height, img, zstreams)
        frames += 1
    img.save(args.out)
    print(f"{frames} frame diterima, disimpan ke {args.out}")
    sock.close()


if __name__ == "__main__":
    sys.exit(main())

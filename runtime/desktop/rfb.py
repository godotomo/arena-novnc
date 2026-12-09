"""Server RFB 3.8 minimal (Raw + Tight/zlib) untuk noVNC."""
import asyncio
import struct
import time
import zlib

import numpy as np

from .ui import compute_damage, to_bgrx_bytes, to_rgb_bytes

PROTOCOL_VERSION = b"RFB 003.008\n"
ENC_RAW = 0
ENC_TIGHT = 7


def _tight_len(n):
    """Panjang 'compact' ala Tight."""
    if n < 0x80:
        return bytes([n])
    if n < 0x4000:
        return bytes([(n & 0x7F) | 0x80, (n >> 7) & 0x7F])
    return bytes([(n & 0x7F) | 0x80, ((n >> 7) & 0x7F) | 0x80, (n >> 14) & 0xFF])


class Session:
    def __init__(self, server, reader, writer):
        self.server = server
        self.desktop = server.desktop
        self.reader = reader
        self.writer = writer
        self.pending = 0
        self.prev = None
        self.last_revision = -1
        self.zlib = zlib.compressobj(6)
        self.mods = set()
        self.prev_mask = 0
        self.closed = False
        self._send_lock = asyncio.Lock()

    # -- handshake --------------------------------------------------------
    async def handshake(self):
        self.writer.write(PROTOCOL_VERSION)
        await self.writer.drain()
        client_version = await self.reader.readexactly(12)
        try:
            major, minor = (int(p) for p in client_version[4:8].split(b"."))
        except Exception:
            major, minor = 3, 8
        if (major, minor) >= (3, 7):
            self.writer.write(b"\x01\x01")  # hanya "None"
            await self.writer.drain()
            sec = (await self.reader.readexactly(1))[0]
            if sec != 1:
                self.writer.write(struct.pack(">I", 1))
                await self.writer.drain()
                raise ConnectionError("security type tidak didukung: %d" % sec)
            self.writer.write(struct.pack(">I", 0))
        else:
            self.writer.write(struct.pack(">I", 1))
        await self.writer.drain()
        await self.reader.readexactly(1)  # ClientInit (shared)

        pf = struct.pack(">BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
        name = b"Sandbox Desktop"
        self.writer.write(
            struct.pack(">HH", self.desktop.width, self.desktop.height)
            + pf + struct.pack(">I", len(name)) + name)
        await self.writer.drain()

    # -- pesan dari klien -------------------------------------------------
    async def read_loop(self):
        while not self.closed:
            mtype = (await self.reader.readexactly(1))[0]
            if mtype == 0:      # SetPixelFormat
                data = await self.reader.readexactly(19)
                bpp = data[3]
                if bpp != 32:
                    pass  # kita tetap kirim 32bpp; noVNC meminta 32bpp
            elif mtype == 1:    # SetColourMapEntries
                head = await self.reader.readexactly(5)
                count = struct.unpack(">H", head[3:5])[0]
                await self.reader.readexactly(6 * count)
            elif mtype == 2:    # SetEncodings
                head = await self.reader.readexactly(3)
                count = struct.unpack(">H", head[1:3])[0]
                await self.reader.readexactly(4 * count)
            elif mtype == 3:    # FramebufferUpdateRequest
                data = await self.reader.readexactly(9)
                incremental, x, y, w, h = struct.unpack(">BHHHH", data)
                if not incremental:
                    self.prev = None
                    self.desktop.dirty = True
                self.pending = min(self.pending + 1, 4)
            elif mtype == 4:    # KeyEvent
                data = await self.reader.readexactly(7)
                down = data[0]
                keysym = struct.unpack(">I", data[3:7])[0]
                self.desktop.key_event(keysym, bool(down), self.mods)
            elif mtype == 5:    # PointerEvent
                data = await self.reader.readexactly(5)
                mask = data[0]
                x, y = struct.unpack(">HH", data[1:5])
                self.desktop.pointer_event(x, y, mask, self.prev_mask)
                self.prev_mask = mask
            elif mtype == 6:    # ClientCutText
                head = await self.reader.readexactly(7)
                length = struct.unpack(">I", head[3:7])[0]
                text = await self.reader.readexactly(length)
                self.server.on_cut_text(self, text)
            else:
                raise ConnectionError("tipe pesan RFB tak dikenal: %d" % mtype)

    # -- kirim update -----------------------------------------------------
    async def pump(self):
        if self.closed or self.pending <= 0:
            return
        image, revision = self.server.snapshot()
        if self.prev is not None and revision == self.last_revision:
            return
        self.last_revision = revision
        cur = np.asarray(image)
        rects = compute_damage(self.prev, cur)
        self.prev = cur.copy()
        if not rects:
            return

        body = bytearray()
        body += b"\x00\x00" + struct.pack(">H", len(rects))
        img = image
        for (x0, y0, x1, y1) in rects:
            w = x1 - x0
            h = y1 - y0
            if w <= 0 or h <= 0:
                continue
            area = w * h
            if area >= 220:
                rgb = to_rgb_bytes(img, (x0, y0, x1, y1))
                body += struct.pack(">HHHHI", x0, y0, w, h, ENC_TIGHT)
                body += b"\x00"  # kontrol: tanpa reset, copy-filter implisit, stream 0
                if len(rgb) < 12:
                    body += rgb
                else:
                    comp = self.zlib.compress(rgb) + self.zlib.flush(zlib.Z_SYNC_FLUSH)
                    body += _tight_len(len(comp)) + comp
            else:
                body += struct.pack(">HHHHI", x0, y0, w, h, ENC_RAW)
                body += to_bgrx_bytes(img, (x0, y0, x1, y1))

        async with self._send_lock:
            self.writer.write(bytes(body))
            await self.writer.drain()
        self.pending -= 1

    async def close(self):
        self.closed = True
        try:
            self.writer.close()
        except Exception:
            pass


class RFBServer:
    def __init__(self, desktop, host="127.0.0.1", port=5900, loop_interval=0.025):
        self.desktop = desktop
        self.host = host
        self.port = port
        self.loop_interval = loop_interval
        self._server = None
        self.sessions = set()
        self.clients = 0
        self.image = None
        self.revision = 0
        self.on_cut_text = lambda session, text: None

    def snapshot(self):
        # Satu render dibagikan ke semua sesi; setiap sesi memiliki prev dan
        # revisinya sendiri agar perubahan tidak dicuri klien lain.
        if self.image is None or self.desktop.dirty:
            self.image = self.desktop.render()
            self.desktop.dirty = False
            self.revision += 1
        return self.image, self.revision

    async def start(self):
        self._server = await asyncio.start_server(
            self._handle, self.host, self.port, reuse_address=True)
        return self

    async def _handle(self, reader, writer):
        peer = writer.get_extra_info("peername")
        printer(f"klien RFB tersambung: {peer}")
        session = Session(self, reader, writer)
        self.sessions.add(session)
        self.clients += 1
        self.desktop.dirty = True
        pump_task = asyncio.ensure_future(self._pump_loop(session))
        try:
            await session.handshake()
            await session.read_loop()
        except (asyncio.IncompleteReadError, ConnectionError, OSError) as exc:
            if not isinstance(exc, asyncio.IncompleteReadError):
                printer(f"sesi RFB berakhir: {exc}")
        finally:
            pump_task.cancel()
            await session.close()
            self.sessions.discard(session)
            printer("klien RFB terputus")

    async def _pump_loop(self, session):
        while not session.closed:
            try:
                self.desktop.tick(time.time())
                await session.pump()
            except (ConnectionError, OSError):
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # jangan matikan server karena bug render
                printer(f"error render: {exc!r}")
            await asyncio.sleep(self.loop_interval)


def printer(msg):
    print(msg, flush=True)

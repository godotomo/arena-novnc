"""Permukaan gambar (PIL) + perhitungan area rusak (damage) berbasis tile."""
import numpy as np
from PIL import Image, ImageDraw

from . import theme

TILE = 64


class Surface:
    """Wrapper tipis di atas PIL Image + ImageDraw."""

    def __init__(self, width, height, image=None):
        self.width = width
        self.height = height
        self.img = image if image is not None else Image.new(
            "RGB", (width, height), theme.BG_TOP)
        self.draw = ImageDraw.Draw(self.img)

    # -- primitives -------------------------------------------------------
    def box(self, xy, fill=None, outline=None, width=1, radius=0):
        if radius:
            self.draw.rounded_rectangle(xy, radius=radius, fill=fill,
                                        outline=outline, width=width)
        else:
            self.draw.rectangle(xy, fill=fill, outline=outline, width=width)

    def text(self, xy, s, fnt, fill, anchor="la"):
        if s:
            self.draw.text(xy, s, font=fnt, fill=fill, anchor=anchor)

    def fit_text(self, xy, s, fnt, fill, max_width, anchor="la"):
        """Gambar teks, potong dengan elipsis bila terlalu panjang."""
        if not s:
            return
        if self.draw.textlength(s, font=fnt) <= max_width:
            self.draw.text(xy, s, font=fnt, fill=fill, anchor=anchor)
            return
        ell = "\u2026"
        lo, hi = 0, len(s)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.draw.textlength(s[:mid] + ell, font=fnt) <= max_width:
                lo = mid
            else:
                hi = mid - 1
        self.draw.text(xy, s[:lo] + ell, font=fnt, fill=fill, anchor=anchor)

    def gradient_wallpaper(self):
        """Latar belakang gradien gelap + kisi halus (digambar sekali)."""
        top = np.array(theme.BG_TOP, dtype=np.float32)
        bot = np.array(theme.BG_BOTTOM, dtype=np.float32)
        col = np.linspace(0.0, 1.0, self.height, dtype=np.float32)[:, None]
        rows = top[None, :] + (bot - top)[None, :] * col
        arr = np.repeat(rows[:, None, :], self.width, axis=1).astype(np.uint8)
        self.img = Image.fromarray(arr, "RGB")
        self.draw = ImageDraw.Draw(self.img)
        for x in range(0, self.width, 48):
            self.draw.line([(x, 0), (x, self.height)], fill=theme.GRID, width=1)
        for y in range(0, self.height, 48):
            self.draw.line([(0, y), (self.width, y)], fill=theme.GRID, width=1)

    def paste(self, image, xy):
        self.img.paste(image, xy)

    def save(self, path):
        self.img.save(path)


def _rects_from_tiles(flags):
    """Gabungkan tile yang berubah menjadi daftar kotak piksel."""
    th, tw = flags.shape
    rects = []
    open_runs = []  # (tx0, tx1, ty0) -> masih bisa diperpanjang ke bawah
    for ty in range(th):
        runs = []
        tx = 0
        while tx < tw:
            if flags[ty, tx]:
                tx2 = tx
                while tx2 + 1 < tw and flags[ty, tx2 + 1]:
                    tx2 += 1
                runs.append((tx, tx2))
                tx = tx2 + 1
            else:
                tx += 1

        new_open = []
        used = [False] * len(runs)
        for tx0, tx1, ty0 in open_runs:
            merged = False
            for i, (rx0, rx1) in enumerate(runs):
                if not used[i] and rx0 == tx0 and rx1 == tx1:
                    used[i] = True
                    merged = True
                    new_open.append((tx0, tx1, ty0))
                    break
            if not merged:
                rects.append((tx0, tx1, ty0, ty - 1))
        for i, (rx0, rx1) in enumerate(runs):
            if not used[i]:
                new_open.append((rx0, rx1, ty))
        open_runs = new_open

    for tx0, tx1, ty0 in open_runs:
        rects.append((tx0, tx1, ty0, th - 1))
    return rects


def compute_damage(prev, cur, max_rects=24):
    """prev/cur: numpy array (H,W,3) uint8. Kembalikan list kotak piksel."""
    if prev is None:
        return [(0, 0, cur.shape[1], cur.shape[0])]
    diff = np.any(prev != cur, axis=2)
    if not diff.any():
        return []

    h, w = diff.shape
    total = int(diff.sum())
    if total > (w * h) // 3:
        return [(0, 0, w, h)]

    th = (h + TILE - 1) // TILE
    tw = (w + TILE - 1) // TILE
    padded = np.zeros((th * TILE, tw * TILE), dtype=bool)
    padded[:h, :w] = diff
    flags = padded.reshape(th, TILE, tw, TILE).any(axis=(1, 3))

    rects = _rects_from_tiles(flags)
    if len(rects) > max_rects:
        ys, xs = np.nonzero(diff)
        return [(int(xs.min()), int(ys.min()),
                 int(xs.max()) + 1, int(ys.max()) + 1)]

    out = []
    for tx0, tx1, ty0, ty1 in rects:
        x0 = tx0 * TILE
        y0 = ty0 * TILE
        x1 = min((tx1 + 1) * TILE, w)
        y1 = min((ty1 + 1) * TILE, h)
        out.append((x0, y0, x1, y1))
    return out


def to_rgb_bytes(image, rect):
    """Ambil potongan gambar sebagai bytes RGB (untuk Tight copy-filter)."""
    region = image.crop(rect)
    return region.tobytes("raw", "RGB")


def to_bgrx_bytes(image, rect):
    """Bytes sesuai pixel format yang kita umumkan (32bpp LE, R<<16 G<<8 B)."""
    region = image.crop(rect)
    return region.tobytes("raw", "BGRX")

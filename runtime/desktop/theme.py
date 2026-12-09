"""Tema warna + font untuk desktop sandbox."""
import os
from functools import lru_cache

from PIL import ImageFont

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_DIR = os.path.join(BASE_DIR, "vendor", "fonts", "ttf")

_FONT_FILES = {
    "sans": "DejaVuSans.ttf",
    "bold": "DejaVuSans-Bold.ttf",
    "mono": "DejaVuSansMono.ttf",
    "mono_bold": "DejaVuSansMono-Bold.ttf",
}


@lru_cache(maxsize=None)
def font(kind="sans", size=13):
    path = os.path.join(FONT_DIR, _FONT_FILES[kind])
    return ImageFont.truetype(path, size)


# --- palet ---------------------------------------------------------------
BG_TOP = (10, 14, 26)
BG_BOTTOM = (30, 42, 68)
GRID = (24, 32, 52)

PANEL = (16, 22, 36)
PANEL_LINE = (44, 58, 88)
PANEL_HOT = (34, 48, 76)

TEXT = (224, 232, 246)
TEXT_DIM = (144, 158, 186)
TEXT_FAINT = (100, 114, 142)
ACCENT = (92, 184, 255)
ACCENT_DIM = (38, 92, 138)

WIN_BG = (18, 24, 38)
WIN_HEAD = (30, 40, 60)
WIN_HEAD_FOCUS = (40, 66, 102)
WIN_EDGE = (48, 62, 92)
WIN_EDGE_FOCUS = (92, 158, 224)
WIN_SHADOW = (6, 8, 14)

ROW_ALT = (24, 32, 50)
ROW_SEL = (34, 70, 108)

TERM_BG = (9, 12, 20)
TERM_FG = (222, 230, 244)
TERM_CURSOR = (140, 210, 255)

BTN = (32, 44, 66)
BTN_HOT = (48, 66, 100)
DANGER = (226, 96, 102)
OK = (110, 208, 140)
WARN = (240, 196, 100)

# palet xterm 256 warna
_BASE16 = [
    (0, 0, 0), (170, 0, 0), (0, 170, 0), (170, 85, 0),
    (0, 0, 170), (170, 0, 170), (0, 170, 170), (170, 170, 170),
    (85, 85, 85), (255, 85, 85), (85, 255, 85), (255, 255, 85),
    (85, 85, 255), (255, 85, 255), (85, 255, 255), (255, 255, 255),
]
_CUBE = [0, 95, 135, 175, 215, 255]


@lru_cache(maxsize=512)
def xterm_color(idx):
    if idx < 16:
        return _BASE16[idx]
    if idx < 232:
        n = idx - 16
        return (_CUBE[n // 36], _CUBE[(n % 36) // 6], _CUBE[n % 6])
    v = 8 + (idx - 232) * 10
    return (v, v, v)

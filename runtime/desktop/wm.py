"""Window manager mini: panel, jendela, fokus, drag, kursor."""
import time

from PIL import Image

from . import theme
from .apps import (FilesApp, PAD, SystemApp, TerminalApp, ViewerApp)
from .terminal import MODIFIER_KEYSYMS
from .ui import Surface

PANEL_H = 32
TITLE_H = 27
BORDER = 1

CURSOR_POLY = [(0, 0), (0, 17), (4, 13), (7, 19), (9, 18), (6, 12), (11, 12)]


class Window:
    def __init__(self, app, x, y, width, height):
        self.app = app
        self.x, self.y = int(x), int(y)
        self.w, self.h = int(width), int(height)
        self.minimized = False
        self._layer = None

    # -- geometri ---------------------------------------------------------
    @property
    def rect(self):
        return (self.x, self.y, self.x + self.w, self.y + self.h)

    @property
    def content_rect(self):
        return (BORDER, TITLE_H, self.w - BORDER, self.h - BORDER)

    @property
    def content_size(self):
        return (self.w - 2 * BORDER, self.h - TITLE_H - BORDER)

    def contains(self, x, y):
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h

    def hit_button(self, x, y):
        """Kembalikan 'close'/'min' bila kena tombol judul."""
        ty = self.y + TITLE_H // 2
        if abs(y - ty) <= 11:
            if self.x + self.w - 20 <= x <= self.x + self.w - 6:
                return "close"
            if self.x + self.w - 42 <= x <= self.x + self.w - 28:
                return "min"
        return None

    # -- render -----------------------------------------------------------
    def render(self, surf, focused):
        x0, y0, x1, y1 = self.rect
        surf.box((x0 + 4, y0 + 6, x1 + 5, y1 + 6), fill=theme.WIN_SHADOW)
        surf.box(self.rect, fill=theme.WIN_BG,
                 outline=theme.WIN_EDGE_FOCUS if focused else theme.WIN_EDGE, width=1)
        head = theme.WIN_HEAD_FOCUS if focused else theme.WIN_HEAD
        surf.box((x0 + 1, y0 + 1, x1 - 1, y0 + TITLE_H), fill=head)

        surf.fit_text((x0 + 10, y0 + 7), self.app.title,
                      theme.font("bold", 12),
                      theme.TEXT if focused else theme.TEXT_DIM,
                      self.w - 70)
        # tombol tutup
        ty = y0 + TITLE_H // 2
        surf.box((x1 - 20, ty - 6, x1 - 8, ty + 6), fill=theme.DANGER, radius=3)
        surf.text((x1 - 16, ty - 6), "×", theme.font("bold", 11), (30, 12, 14))
        surf.box((x1 - 42, ty - 6, x1 - 30, ty + 6), fill=theme.BTN, radius=3)
        surf.text((x1 - 38, ty - 7), "–", theme.font("bold", 12), theme.TEXT_DIM)

        cw, ch = self.content_size
        if cw <= 0 or ch <= 0:
            return
        if self._layer is None or self._layer.size != (cw, ch):
            self._layer = Image.new("RGB", (cw, ch), theme.WIN_BG)
        sub = Surface(cw, ch, image=self._layer)
        self.app.render(sub, (0, 0, cw, ch))
        surf.img.paste(self._layer, (x0 + BORDER, y0 + TITLE_H))


class Desktop:
    def __init__(self, width=1440, height=900):
        self.width = width
        self.height = height
        self.windows = []
        self.focused = None
        self.dirty = True
        self.pointer = (width // 2, height // 2)
        self.modifiers = set()
        self._drag = None
        self._press = None
        self._panel_hover = None
        self._btn_hover = None
        self._last_clock = ""
        self._surface = Surface(width, height)
        self._surface.gradient_wallpaper()
        self._last_minute = None
        self._pending_actions = []

        self.open_terminal(x=44, y=54, width=880, height=560)
        self.open_files(x=944, y=54, width=452, height=404)
        self.open_system(x=944, y=482, width=452, height=354)
        self.focus(self._find("terminal"))

    # -- utilitas ---------------------------------------------------------
    def mark_dirty(self):
        self.dirty = True

    def _cascade(self):
        n = len(self.windows)
        return 60 + 26 * (n % 6), 60 + 26 * (n % 6)

    def _add(self, app, x=None, y=None, width=None, height=None):
        if width:
            app.width = width
        if height:
            app.height = height
        w, h = app.width, app.height
        if x is None or y is None:
            x, y = self._cascade()
        if x + w > self.width - 20:
            x = max(20, self.width - w - 20)
        if y + h > self.height - PANEL_H - 20:
            y = max(PANEL_H + 10, self.height - h - 20)
        win = Window(app, x, y, w, h)
        self.windows.append(win)
        self.focus(win)
        self.dirty = True
        return win

    def focus(self, win):
        if win is None:
            return
        if win in self.windows:
            self.windows.remove(win)
            self.windows.append(win)
        win.minimized = False
        self.focused = win
        self.dirty = True

    def close_window(self, win):
        try:
            win.app.close()
        except Exception:
            pass
        if win in self.windows:
            self.windows.remove(win)
        if self.focused is win:
            self.focused = self.windows[-1] if self.windows else None
        self.dirty = True

    # -- pembuka aplikasi -------------------------------------------------
    def _find(self, kind):
        for win in self.windows:
            if win.app.kind == kind:
                return win
        return None

    def open_terminal(self, cwd=None, **geom):
        win = self._find("terminal")
        if win:
            self.focus(win)
            return win
        return self._add(TerminalApp(self, cwd=cwd), **geom)

    def open_files(self, path=None, **geom):
        win = self._find("files")
        if win:
            self.focus(win)
            return win
        return self._add(FilesApp(self, path=path), **geom)

    def open_system(self, **geom):
        win = self._find("system")
        if win:
            self.focus(win)
            return win
        return self._add(SystemApp(self), **geom)

    def open_viewer(self, path):
        for win in self.windows:
            if win.app.kind == "viewer" and getattr(win.app, "path", None) == path:
                self.focus(win)
                return win
        return self._add(ViewerApp(self, path))

    # -- event pointer ----------------------------------------------------
    def pointer_event(self, x, y, mask, prev_mask):
        self.pointer = (int(x), int(y))
        wheel_up = bool(mask & 8) and not (prev_mask & 8)
        wheel_down = bool(mask & 16) and not (prev_mask & 16)
        pressed = mask & 7
        prev_pressed = prev_mask & 7
        self.dirty = True

        if wheel_up or wheel_down:
            win = self._window_at(x, y)
            if win:
                self.focus(win)
                cx, cy = self._to_content(win, x, y)
                win.app.on_wheel(cx, cy, wheel_up)
            return

        if pressed and not prev_pressed:
            self._on_press(x, y)
        elif not pressed and prev_pressed:
            self._on_release(x, y)
        else:
            self._on_move(x, y, pressed)

    def _window_at(self, x, y):
        for win in reversed(self.windows):
            if not win.minimized and win.contains(x, y):
                return win
        return None

    @staticmethod
    def _to_content(win, x, y):
        return (x - win.x - BORDER, y - win.y - TITLE_H)

    def _on_press(self, x, y):
        if y < PANEL_H:
            self._panel_click(x, y)
            return
        win = self._window_at(x, y)
        if win is None:
            return
        self.focus(win)
        button = win.hit_button(x, y)
        if button == "close":
            self._pending_actions.append(("close", win))
            return
        if button == "min":
            win.minimized = True
            self.focused = None
            self.dirty = True
            return
        if y - win.y <= TITLE_H:
            self._drag = (win, x - win.x, y - win.y)
            return
        cx, cy = self._to_content(win, x, y)
        win.app.on_pointer(cx, cy, "down", 1, self.modifiers)

    def _on_move(self, x, y, pressed):
        if self._drag:
            win, dx, dy = self._drag
            win.x = max(-win.w + 80, min(self.width - 80, x - dx))
            win.y = max(PANEL_H, min(self.height - 40, y - dy))
            self.dirty = True
            return
        if pressed:
            win = self._window_at(x, y)
            if win:
                cx, cy = self._to_content(win, x, y)
                win.app.on_pointer(cx, cy, "move", 1, self.modifiers)
        # hover untuk panel
        hover = self._panel_hit(x, y) if y < PANEL_H else None
        if hover != self._panel_hover:
            self._panel_hover = hover
            self.dirty = True

    def _on_release(self, x, y):
        self._drag = None
        for action in self._pending_actions:
            if action[0] == "close":
                self.close_window(action[1])
        self._pending_actions.clear()
        win = self._window_at(x, y)
        if win:
            cx, cy = self._to_content(win, x, y)
            win.app.on_pointer(cx, cy, "up", 0, self.modifiers)

    # -- panel ------------------------------------------------------------
    def _panel_buttons(self):
        labels = [("terminal", "Terminal"), ("files", "Files"), ("system", "System")]
        out = []
        x = 190
        fnt = theme.font("sans", 12)
        for kind, label in labels:
            w = int(fnt.getlength(label)) + 26
            out.append((kind, label, x, x + w))
            x += w + 6
        return out

    def _panel_hit(self, x, y):
        for kind, label, x0, x1 in self._panel_buttons():
            if x0 <= x <= x1:
                return kind
        # taskbar windows
        x = self.width // 2 - self._taskbar_width() // 2
        for win in self.windows:
            tw = self._task_width(win.app.title)
            if x <= self.pointer[0] <= x + tw and y < PANEL_H:
                return ("task", id(win))
            x += tw + 4
        return None

    def _task_width(self, title):
        return min(190, int(theme.font("sans", 11).getlength(title)) + 34)

    def _taskbar_width(self):
        if not self.windows:
            return 0
        return sum(self._task_width(w.app.title) + 4 for w in self.windows)

    def _panel_click(self, x, y):
        for kind, label, x0, x1 in self._panel_buttons():
            if x0 <= x <= x1:
                if kind == "terminal":
                    self.open_terminal()
                elif kind == "files":
                    self.open_files()
                elif kind == "system":
                    self.open_system()
                self.dirty = True
                return
        start = self.width // 2 - self._taskbar_width() // 2
        for win in self.windows:
            tw = self._task_width(win.app.title)
            if start <= x <= start + tw:
                if win.minimized:
                    self.focus(win)
                elif self.focused is win:
                    win.minimized = True
                    self.focused = None
                else:
                    self.focus(win)
                self.dirty = True
                return
            start += tw + 4

    # -- keyboard ---------------------------------------------------------
    def key_event(self, keysym, down, mods):
        if keysym in MODIFIER_KEYSYMS:
            name = MODIFIER_KEYSYMS[keysym]
            if down:
                self.modifiers.add(name)
            else:
                self.modifiers.discard(name)
            self.dirty = True
            return
        if down and {"ctrl", "alt"} <= self.modifiers:
            ch = None
            if 0x40 <= keysym <= 0x7F:
                ch = chr(keysym).lower()
            elif 0xFFE1 <= keysym <= 0xFFFF:
                ch = None
            if ch == "t":
                self.open_terminal()
                return
            if ch == "f":
                self.open_files()
                return
        win = self.focused
        if win and not win.minimized:
            win.app.on_key(keysym, self.modifiers, down)
        self.dirty = True

    # -- jam / tick -------------------------------------------------------
    def tick(self, now):
        for win in list(self.windows):
            if win.app.tick(now):
                self.dirty = True
        stamp = time.strftime("%a %d %b %H:%M:%S")
        if stamp != self._last_clock:
            self._last_clock = stamp
            self.dirty = True
        if int(now * 2) != self._last_minute:
            self._last_minute = int(now * 2)
            if self.focused and self.focused.app.kind == "terminal":
                self.dirty = True

    # -- render -----------------------------------------------------------
    def render(self):
        surf = self._surface
        surf.paste(self._wallpaper(), (0, 0))

        for win in self.windows:
            if win.minimized:
                continue
            win.render(surf, win is self.focused)

        self._render_panel(surf)
        self._render_cursor(surf)
        return surf.img

    def _wallpaper(self):
        if getattr(self, "_wall", None) is None:
            self._wall = self._surface.img.copy()
        return self._wall

    def _render_panel(self, surf):
        surf.box((0, 0, self.width, PANEL_H), fill=theme.PANEL)
        surf.box((0, PANEL_H - 1, self.width, PANEL_H), fill=theme.PANEL_LINE)
        surf.text((12, 9), "◆", theme.font("sans", 13), theme.ACCENT)
        surf.text((32, 9), "Sandbox Desktop", theme.font("bold", 12), theme.TEXT)

        for kind, label, x0, x1 in self._panel_buttons():
            hot = self._panel_hover == kind
            surf.box((x0, 5, x1, PANEL_H - 5), fill=theme.PANEL_HOT if hot else theme.BTN,
                     radius=6)
            surf.text(((x0 + x1) // 2, PANEL_H // 2), label, theme.font("sans", 12),
                      theme.TEXT, anchor="mm")

        start = self.width // 2 - self._taskbar_width() // 2
        for win in self.windows:
            tw = self._task_width(win.app.title)
            active = win is self.focused
            hot = self._panel_hover == ("task", id(win))
            fill = theme.ACCENT_DIM if active else (theme.PANEL_HOT if hot else (26, 34, 52))
            surf.box((start, 6, start + tw, PANEL_H - 6), fill=fill, radius=5)
            surf.fit_text((start + 10, 10), win.app.title, theme.font("sans", 11),
                          theme.TEXT if active else theme.TEXT_DIM, tw - 18)
            start += tw + 4

        surf.text((self.width - 14, PANEL_H // 2), self._last_clock,
                  theme.font("mono", 12), theme.TEXT_DIM, anchor="rm")

    def _render_cursor(self, surf):
        px, py = self.pointer
        pts = [(px + dx, py + dy) for dx, dy in CURSOR_POLY]
        surf.draw.polygon(pts, fill=(250, 250, 255), outline=(20, 24, 36))
        inner = [(px + dx, py + dy) for dx, dy in CURSOR_POLY[1:8]]
        surf.draw.polygon(inner, fill=(16, 20, 30), outline=(250, 250, 255))

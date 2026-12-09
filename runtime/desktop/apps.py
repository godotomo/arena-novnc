"""Aplikasi desktop: Terminal, Files, Viewer, System Monitor."""
import os
import shutil
import time

from . import theme
from .terminal import Terminal, keysym_char

PAD = 8


class App:
    kind = "app"
    default_size = (700, 460)

    def __init__(self, wm):
        self.wm = wm
        self.title = "App"
        self.width = self.default_size[0]
        self.height = self.default_size[1]

    def render(self, surf, rect):
        pass

    def on_pointer(self, x, y, action, button, mods):
        return False

    def on_wheel(self, x, y, up):
        return False

    def on_key(self, keysym, mods, down):
        return False

    def tick(self, now):
        return False

    def resize(self, width, height):
        self.width, self.height = width, height

    def close(self):
        pass


class TerminalApp(App):
    kind = "terminal"
    default_size = (820, 520)

    def __init__(self, wm, cwd=None):
        super().__init__(wm)
        self.title = "Terminal"
        self.cell_w = 9
        self.cell_h = 17
        self.font = theme.font("mono", 13)
        self.font_bold = theme.font("mono_bold", 13)
        self.cell_w = int(round(self.font.getlength("M"))) or 8
        self.cell_h = 17
        self.term = Terminal(80, 24, cwd=cwd, notify=self._dirty)
        self.focused = False

    def _dirty(self):
        self.wm.mark_dirty()

    def grid_size(self):
        cols = max(20, (self.width - 2 * PAD) // self.cell_w)
        rows = max(6, (self.height - 2 * PAD) // self.cell_h)
        return cols, rows

    def render(self, surf, rect):
        x0, y0, x1, y1 = rect
        cols, rows = self.grid_size()
        self.term.resize(cols, rows)
        surf.box(rect, fill=theme.TERM_BG)

        lines = self.term.visible_lines()
        for row_i in range(min(rows, len(lines))):
            row = lines[row_i]
            y = y0 + PAD + row_i * self.cell_h
            col = 0
            while col < min(cols, len(row)):
                cell = row[col]
                ch, fg, bg, flags = cell
                bold = bool(flags & 1)
                inv = bool(flags & 4)
                fg_col = theme.xterm_color(fg) if isinstance(fg, int) else theme.TERM_FG
                bg_col = theme.xterm_color(bg) if isinstance(bg, int) else theme.TERM_BG
                if inv:
                    fg_col, bg_col = bg_col, fg_col
                run = 1
                while col + run < min(cols, len(row)):
                    nxt = row[col + run]
                    if nxt[1] != cell[1] or nxt[2] != cell[2] or (nxt[3] & 5) != (flags & 5):
                        break
                    run += 1
                if bg_col != theme.TERM_BG:
                    surf.box((x0 + PAD + col * self.cell_w, y,
                              x0 + PAD + (col + run) * self.cell_w, y + self.cell_h),
                             fill=bg_col)
                text = "".join(row[col + k][0] for k in range(run)).rstrip()
                if text.strip():
                    surf.text((x0 + PAD + col * self.cell_w, y),
                              text, self.font_bold if bold else self.font, fg_col)
                col += run

        # kursor
        if self.focused and self.term.cursor_visible and self.term.view_offset == 0:
            if int(time.time() * 2) % 2 == 0:
                cx = x0 + PAD + self.term.cx * self.cell_w
                cy = y0 + PAD + self.term.cy * self.cell_h
                surf.box((cx, cy + self.cell_h - 2, cx + self.cell_w, cy + self.cell_h),
                         fill=theme.TERM_CURSOR)

        if self.term.exited and self.term.exit_note:
            surf.box((x0 + PAD, y1 - PAD - 20, x1 - PAD, y1 - PAD),
                     fill=(40, 26, 30))
            surf.fit_text((x0 + PAD + 8, y1 - PAD - 18), self.term.exit_note,
                          theme.font("sans", 11), theme.WARN, self.width - 4 * PAD)

    def on_pointer(self, x, y, action, button, mods):
        if action == "down":
            self.focused = True
        return True

    def on_wheel(self, x, y, up):
        self.term.scroll(-3 if up else 3)
        self._dirty()
        return True

    def on_key(self, keysym, mods, down):
        self.focused = True
        if down:
            self.term.key(keysym, mods)
            if self.term.view_offset:
                self.term.view_offset = 0
        return True

    def tick(self, now):
        return self.term.read_available()

    def close(self):
        self.term.close()


class FilesApp(App):
    kind = "files"
    default_size = (620, 470)

    ROW_H = 24

    def __init__(self, wm, path=None):
        super().__init__(wm)
        self.title = "Files"
        self.path = path or os.path.expanduser("~")
        self.entries = []
        self.selected = 0
        self.scroll = 0
        self.font = theme.font("sans", 12)
        self.font_b = theme.font("bold", 12)
        self.mono = theme.font("mono", 11)
        self._load()

    def _load(self):
        items = []
        try:
            with os.scandir(self.path) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir()
                        stat = entry.stat()
                        items.append((entry.name, is_dir, stat.st_size, stat.st_mtime))
                    except OSError:
                        continue
        except OSError:
            items = []
        items.sort(key=lambda e: (not e[1], e[0].lower()))
        if self.path != "/":
            items.insert(0, ("..", True, 0, 0))
        self.entries = items
        self.selected = min(self.selected, max(0, len(items) - 1))
        self.scroll = 0

    def _rows_visible(self):
        return max(1, (self.height - 34) // self.ROW_H)

    def render(self, surf, rect):
        x0, y0, x1, y1 = rect
        surf.box(rect, fill=theme.WIN_BG)
        surf.box((x0, y0, x1, y0 + 28), fill=(26, 34, 52))
        surf.fit_text((x0 + 10, y0 + 8), self.path.replace(os.path.expanduser("~"), "~"),
                      self.mono, theme.ACCENT, self.width - 20)

        rows = self._rows_visible()
        if self.selected < self.scroll:
            self.scroll = self.selected
        if self.selected >= self.scroll + rows:
            self.scroll = self.selected - rows + 1

        for i in range(rows):
            idx = self.scroll + i
            if idx >= len(self.entries):
                break
            name, is_dir, size, mtime = self.entries[idx]
            y = y0 + 34 + i * self.ROW_H
            if idx == self.selected:
                surf.box((x0 + 4, y, x1 - 4, y + self.ROW_H), fill=theme.ROW_SEL)
            elif i % 2:
                surf.box((x0 + 4, y, x1 - 4, y + self.ROW_H), fill=theme.ROW_ALT)
            icon_col = theme.ACCENT if is_dir else theme.TEXT_DIM
            surf.text((x0 + 12, y + 5), "▸" if is_dir else "·", self.font, icon_col)
            hidden = name.startswith(".")
            surf.fit_text((x0 + 30, y + 5), name,
                          self.font_b if is_dir else self.font,
                          theme.TEXT_FAINT if hidden else theme.TEXT,
                          self.width - 170)
            if not is_dir:
                surf.text((x1 - 130, y + 6), _human_size(size), self.mono, theme.TEXT_DIM)
            surf.text((x1 - 66, y + 6),
                      time.strftime("%d %b", time.localtime(mtime)) if mtime else "",
                      self.mono, theme.TEXT_FAINT)

        count = len(self.entries)
        surf.text((x0 + 10, y1 - 18), f"{count} item", self.mono, theme.TEXT_FAINT)

    def on_pointer(self, x, y, action, button, mods):
        if action != "down":
            return True
        if y < 34:
            return True
        idx = self.scroll + (y - 34) // self.ROW_H
        if 0 <= idx < len(self.entries):
            self.selected = idx
            name, is_dir, size, mtime = self.entries[idx]
            target = os.path.normpath(os.path.join(self.path, name))
            if is_dir:
                self.path = target
                self.selected = 0
                self._load()
            else:
                self.wm.open_viewer(target)
        self.wm.mark_dirty()
        return True

    def on_wheel(self, x, y, up):
        self.selected = max(0, min(len(self.entries) - 1,
                                   self.selected + (-3 if up else 3)))
        self.wm.mark_dirty()
        return True

    def on_key(self, keysym, mods, down):
        if not down:
            return True
        if keysym == 0xFF54:
            self.selected = min(len(self.entries) - 1, self.selected + 1)
        elif keysym == 0xFF52:
            self.selected = max(0, self.selected - 1)
        elif keysym in (0xFF0D, 0xFF8D):
            if self.entries:
                name, is_dir, _, _ = self.entries[self.selected]
                target = os.path.normpath(os.path.join(self.path, name))
                if is_dir:
                    self.path = target
                    self.selected = 0
                    self._load()
                else:
                    self.wm.open_viewer(target)
        self.wm.mark_dirty()
        return True


class ViewerApp(App):
    kind = "viewer"
    default_size = (720, 520)

    def __init__(self, wm, path):
        super().__init__(wm)
        self.path = path
        self.title = os.path.basename(path) or path
        self.font = theme.font("mono", 12)
        self.scroll = 0
        self.lines = []
        self.error = None
        try:
            size = os.path.getsize(path)
            if size > 512 * 1024:
                with open(path, "rb") as fh:
                    data = fh.read(512 * 1024)
                self.error = "hanya 512 KB pertama ditampilkan"
            else:
                with open(path, "rb") as fh:
                    data = fh.read()
            text = data.decode("utf-8", "replace")
            self.lines = text.replace("\r\n", "\n").replace("\t", "    ").split("\n")
        except OSError as exc:
            self.error = str(exc)
            self.lines = []
        self.line_h = 16

    def render(self, surf, rect):
        x0, y0, x1, y1 = rect
        surf.box(rect, fill=theme.TERM_BG)
        surf.box((x0, y0, x1, y0 + 26), fill=(26, 34, 52))
        surf.fit_text((x0 + 10, y0 + 6), self.path, theme.font("sans", 11),
                      theme.TEXT_DIM, self.width - 20)
        surf.box((x0, y0 + 26, x1, y0 + 27), fill=theme.WIN_EDGE)

        max_lines = max(1, (self.height - 32) // self.line_h)
        self.scroll = max(0, min(self.scroll, max(0, len(self.lines) - max_lines)))
        for i in range(max_lines):
            idx = self.scroll + i
            if idx >= len(self.lines):
                break
            line = self.lines[idx].rstrip("\n")
            if len(line) > 200:
                line = line[:200] + "…"
            surf.text((x0 + 10, y0 + 32 + i * self.line_h), line, self.font, (206, 216, 232))

        if self.error:
            surf.box((x0, y1 - 22, x1, y1), fill=(52, 34, 30))
            surf.fit_text((x0 + 10, y1 - 18), self.error, theme.font("sans", 11),
                          theme.WARN, self.width - 20)

    def on_wheel(self, x, y, up):
        self.scroll = max(0, self.scroll + (-3 if up else 3))
        self.wm.mark_dirty()
        return True

    def on_key(self, keysym, mods, down):
        if not down:
            return True
        if keysym in (0xFF54, 0xFF56):
            self.scroll += 3
        elif keysym in (0xFF52, 0xFF55):
            self.scroll = max(0, self.scroll - 3)
        elif keysym == 0xFF50:
            self.scroll = 0
        self.wm.mark_dirty()
        return True


class SystemApp(App):
    kind = "system"
    default_size = (430, 360)

    def __init__(self, wm):
        super().__init__(wm)
        self.title = "System"
        self.font = theme.font("sans", 12)
        self.font_b = theme.font("bold", 12)
        self.mono = theme.font("mono", 11)
        self._last = 0.0
        self._cpu = self._read_cpu_totals()
        self._cpu_pct = 0.0

    @staticmethod
    def _read_cpu_totals():
        try:
            with open("/proc/stat") as fh:
                parts = fh.readline().split()[1:]
            vals = [int(v) for v in parts]
            idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
            return sum(vals), idle
        except Exception:
            return 0, 0

    def _sample(self):
        total, idle = self._read_cpu_totals()
        dt = total - self._cpu[0]
        di = idle - self._cpu[1]
        if dt > 0:
            self._cpu_pct = max(0.0, min(100.0, 100.0 * (dt - di) / dt))
        self._cpu = (total, idle)

    def tick(self, now):
        if now - self._last >= 1.0:
            self._last = now
            self._sample()
            return True
        return False

    def render(self, surf, rect):
        x0, y0, x1, y1 = rect
        surf.box(rect, fill=theme.WIN_BG)
        y = y0 + 14
        surf.text((x0 + 16, y), "Sandbox Desktop", self.font_b, theme.ACCENT)
        y += 26

        uname = os.uname()
        mem_total, mem_avail = 0, 0
        try:
            with open("/proc/meminfo") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        mem_total = int(line.split()[1])
                    elif line.startswith("MemAvailable:"):
                        mem_avail = int(line.split()[1])
        except Exception:
            pass
        load = os.getloadavg()
        try:
            with open("/proc/uptime") as fh:
                up = float(fh.read().split()[0])
        except Exception:
            up = 0.0
        disk = shutil.disk_usage("/")

        rows = [
            ("Host", uname.nodename),
            ("Kernel", f"{uname.sysname} {uname.release}"),
            ("Uptime", f"{int(up // 3600)}h {int(up % 3600 // 60)}m"),
            ("CPU", f"{os.cpu_count()} core · {self._cpu_pct:4.1f}%"),
            ("Load", f"{load[0]:.2f}  {load[1]:.2f}  {load[2]:.2f}"),
            ("Memory", f"{_human_size((mem_total - mem_avail) * 1024)} / {_human_size(mem_total * 1024)}"),
            ("Disk /", f"{_human_size(disk.used)} / {_human_size(disk.total)}"),
        ]
        for label, value in rows:
            surf.text((x0 + 16, y), label, self.font, theme.TEXT_FAINT)
            surf.fit_text((x0 + 100, y), value, self.mono, theme.TEXT, self.width - 120)
            y += 22

        y += 8
        if mem_total:
            frac = (mem_total - mem_avail) / mem_total
            surf.box((x0 + 16, y, x1 - 16, y + 10), fill=(28, 36, 54))
            surf.box((x0 + 16, y, x0 + 16 + int((self.width - 32) * frac), y + 10),
                     fill=theme.ACCENT if frac < 0.8 else theme.DANGER)
            y += 18
            surf.text((x0 + 16, y), "penggunaan memori", self.mono, theme.TEXT_FAINT)


def _human_size(num):
    try:
        num = float(num)
    except (TypeError, ValueError):
        return "-"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return "-"

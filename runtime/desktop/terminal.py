"""Terminal emulator: shell sungguhan lewat pty, parser ANSI/UTF-8."""
import codecs
import fcntl
import os
import pty
import signal
import struct
import termios

BLANK = (" ", None, None, 0)

CSI_FINAL = set("@`ABCDEFGHIJKLMPSTXZabcdefghlmnqrstu")

_KEY_BYTES = {
    0xFF0D: b"\r", 0xFF8D: b"\r",
    0xFF08: b"\x7f",
    0xFF09: b"\t",
    0xFF1B: b"\x1b",
    0xFF51: b"\x1b[D", 0xFF52: b"\x1b[A", 0xFF53: b"\x1b[C", 0xFF54: b"\x1b[B",
    0xFF50: b"\x1b[H", 0xFF57: b"\x1b[F",
    0xFF55: b"\x1b[5~", 0xFF56: b"\x1b[6~",
    0xFFFF: b"\x1b[3~", 0xFF63: b"\x1b[2~",
    0xFFBE: b"\x1bOP", 0xFFBF: b"\x1bOQ", 0xFFC0: b"\x1bOR", 0xFFC1: b"\x1bOS",
    0xFFC2: b"\x1b[15~", 0xFFC3: b"\x1b[17~", 0xFFC4: b"\x1b[18~",
    0xFFC5: b"\x1b[19~", 0xFFC6: b"\x1b[20~", 0xFFC7: b"\x1b[21~",
    0xFFC8: b"\x1b[23~", 0xFFC9: b"\x1b[24~",
    0xFF95: b"/", 0xFFAA: b"*", 0xFFAD: b"-", 0xFFAB: b"+", 0xFF9A: b"7",
    0xFF9B: b"8", 0xFF9C: b"9", 0xFF9D: b"4", 0xFF9E: b"5", 0xFF9F: b"6",
    0xFFB0: b"0", 0xFFB1: b"1", 0xFFB2: b"2", 0xFFB3: b"3", 0xFFB4: b"4",
    0xFFB5: b"5", 0xFFB6: b"6", 0xFFB7: b"7", 0xFFB8: b"8", 0xFFB9: b"9",
    0xFFAC: b".", 0xFFBD: b"\r",
}

MODIFIER_KEYSYMS = {
    0xFFE1: "shift", 0xFFE2: "shift",
    0xFFE3: "ctrl", 0xFFE4: "ctrl",
    0xFFE7: "meta", 0xFFE8: "meta",
    0xFFE9: "alt", 0xFFEA: "alt",
    0xFFEB: "super", 0xFFEC: "super",
    0xFF7E: "mode_switch", 0xFF13: "pause",
}


def keysym_char(keysym):
    """Konversi keysym X11 ke karakter Unicode (atau None)."""
    if 0x1000000 <= keysym <= 0x1100000:
        return chr(keysym - 0x1000000)
    if 0x20 <= keysym <= 0x7E:
        return chr(keysym)
    if 0xA0 <= keysym <= 0xFF:
        return chr(keysym)
    specials = {
        0xFF0D: "\r", 0xFF08: "\x7f", 0xFF09: "\t", 0xFF1B: "\x1b",
    }
    return specials.get(keysym)


class Terminal:
    MAX_SCROLLBACK = 2000
    HISTORY_LIMIT = 400

    def __init__(self, cols, rows, cwd=None, shell=None, notify=None):
        self.cols = max(20, cols)
        self.rows = max(6, rows)
        self.cwd = cwd or os.path.expanduser("~")
        self.shell = shell or "/bin/bash"
        self.notify = notify or (lambda: None)

        self.grid = [self._blank_row() for _ in range(self.rows)]
        self.scrollback = []
        self.alt_saved = None
        self.view_offset = 0

        self.cx = 0
        self.cy = 0
        self.wrap_pending = False
        self.top_margin = 0
        self.bot_margin = self.rows - 1

        self.fg = None
        self.bg = None
        self.bold = False
        self.underline = False
        self.inverse = False
        self.cursor_visible = True
        self.saved_cursor = (0, 0, None, None, False)

        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._state = "normal"
        self._csi = ""
        self._osc = ""
        self._osc_esc = False

        self.fd = None
        self.pid = None
        self.exited = False
        self.exit_note = ""
        self._start_shell()

    # -- proses -----------------------------------------------------------
    def _start_shell(self):
        env = dict(os.environ)
        env.update({
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
            "DISPLAY": "",
            "PS1": "\\[\\e[38;5;110m\\]sandbox\\[\\e[0m\\]:\\[\\e[38;5;180m\\]\\w\\[\\e[0m\\]$ ",
            "PROMPT_COMMAND": "",
            "HISTFILE": os.path.expanduser("~/.bash_history"),
        })
        env.pop("DISPLAY", None)
        pid, fd = pty.fork()
        if pid == 0:  # child
            try:
                os.chdir(self.cwd)
            except OSError:
                pass
            try:
                os.execvpe(self.shell, [self.shell, "-i"], env)
            except Exception:
                os._exit(1)
        self.pid, self.fd = pid, fd
        try:
            os.set_blocking(fd, False)
        except Exception:
            pass
        self._set_winsize()

    def _set_winsize(self):
        if self.fd is None:
            return
        try:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ,
                        struct.pack("HHHH", self.rows, self.cols, 0, 0))
        except OSError:
            pass

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGHUP)
            except OSError:
                pass
            self.pid = None

    def read_available(self):
        """Baca output pty (non-blocking). Kembalikan True bila ada data."""
        if self.fd is None:
            return False
        got = False
        for _ in range(32):
            try:
                data = os.read(self.fd, 65536)
            except BlockingIOError:
                break
            except OSError:
                data = b""
            if not data:
                if not self.exited:
                    self.exited = True
                    self.exit_note = "shell berhenti - tekan Enter untuk mulai ulang"
                    self.notify()
                break
            got = True
            self._feed(self._decoder.decode(data))
        if got:
            self.notify()
        return got

    def send(self, payload):
        if self.fd is None or not payload:
            return
        try:
            os.write(self.fd, payload)
        except OSError:
            pass

    def writeline(self, text):
        self._feed(text + "\r\n")
        self.notify()

    # -- input keyboard ---------------------------------------------------
    def key(self, keysym, mods):
        mods = mods or set()
        if self.exited and keysym in (0xFF0D,):
            self.restart()
            return
        if "ctrl" in mods:
            ch = keysym_char(keysym)
            if ch and "a" <= ch.lower() <= "z":
                self.send(bytes([ord(ch.lower()) - 0x60]))
                return
            ctrl_map = {"@": 0, "[": 27, "\\": 28, "]": 29, "^": 30, "_": 31,
                        " ": 0, "/": 31}
            if ch in ctrl_map:
                self.send(bytes([ctrl_map[ch]]))
                return
        if keysym in _KEY_BYTES:
            self.send(_KEY_BYTES[keysym])
            return
        ch = keysym_char(keysym)
        if ch:
            self.send(ch.encode("utf-8", "replace"))

    # -- parser -----------------------------------------------------------
    def _blank_row(self):
        return [BLANK] * self.cols

    def _scroll_up(self, n=1, region_only=False):
        top, bot = (self.top_margin, self.bot_margin) if region_only else (0, self.rows - 1)
        for _ in range(max(1, n)):
            removed = self.grid[top]
            if top == 0 and self.alt_saved is None:
                self.scrollback.append(removed)
                if len(self.scrollback) > self.MAX_SCROLLBACK:
                    del self.scrollback[0:len(self.scrollback) - self.MAX_SCROLLBACK]
            if self.view_offset:
                self.view_offset = min(self.view_offset + 1, len(self.scrollback))
            del self.grid[top]
            self.grid.insert(bot, self._blank_row())

    def _scroll_down(self, n=1):
        for _ in range(max(1, n)):
            self.grid.pop(self.bot_margin)
            self.grid.insert(self.top_margin, self._blank_row())

    def _newline(self):
        self.wrap_pending = False
        if self.cy == self.bot_margin:
            self._scroll_up(1, region_only=True)
        elif self.cy < self.rows - 1:
            self.cy += 1

    def _put(self, ch):
        if self.wrap_pending:
            self.cx = 0
            self._newline()
            self.wrap_pending = False
        if self.cx >= self.cols:
            self.cx = 0
            self._newline()
        cell = (ch,
                self.fg,
                self.bg,
                1 * self.bold + 2 * self.underline + 4 * self.inverse)
        self.grid[self.cy][self.cx] = cell
        if self.cx == self.cols - 1:
            self.wrap_pending = True
        else:
            self.cx += 1

    def _feed(self, text):
        for ch in text:
            self._step(ch)

    def _step(self, ch):
        st = self._state
        if st == "normal":
            if ch == "\x1b":
                self._state = "esc"
            elif ch == "\r":
                self.cx = 0
                self.wrap_pending = False
            elif ch == "\n":
                self._newline()
            elif ch == "\b":
                if self.wrap_pending:
                    self.wrap_pending = False
                elif self.cx > 0:
                    self.cx -= 1
            elif ch == "\t":
                nxt = min(self.cols - 1, ((self.cx // 8) + 1) * 8)
                self.cx = nxt
            elif ch == "\x07":
                pass
            elif ch == "\x0e" or ch == "\x0f":
                pass
            elif ch == "\x00":
                pass
            elif ch < " ":
                pass
            else:
                self._put(ch)
        elif st == "esc":
            if ch == "[":
                self._state = "csi"
                self._csi = ""
            elif ch == "]":
                self._state = "osc"
                self._osc = ""
                self._osc_esc = False
            elif ch in "()*+-./#":
                self._state = "charset"
            elif ch == "M":
                if self.cy == self.top_margin:
                    self._scroll_down(1)
                else:
                    self.cy = max(0, self.cy - 1)
                self._state = "normal"
            elif ch == "7":
                self.saved_cursor = (self.cx, self.cy, self.fg, self.bg, self.bold)
                self._state = "normal"
            elif ch == "8":
                self.cx, self.cy, self.fg, self.bg, self.bold = self.saved_cursor
                self._state = "normal"
            elif ch == "D":
                self._newline()
                self._state = "normal"
            elif ch == "E":
                self.cx = 0
                self._newline()
                self._state = "normal"
            elif ch == "c":
                self.reset()
                self._state = "normal"
            else:
                self._state = "normal"
        elif st == "charset":
            self._state = "normal"
        elif st == "osc":
            if ch == "\x07" or (self._osc_esc and ch == "\\"):
                self._state = "normal"
                self._osc_esc = False
            else:
                self._osc_esc = (ch == "\x1b")
        elif st == "csi":
            if ch in CSI_FINAL and self._csi or (ch in CSI_FINAL and not self._csi):
                self._state = "normal"
                self._csi_step(self._csi, ch)
            elif 0x40 <= ord(ch) <= 0x7E:
                self._state = "normal"
            else:
                self._csi += ch
                if len(self._csi) > 64:
                    self._state = "normal"

    def _csi_step(self, body, final):
        private = body.startswith("?")
        if private:
            body = body[1:]
        params = []
        for part in body.split(";"):
            try:
                params.append(int(part) if part else 0)
            except ValueError:
                params.append(0)

        def p(idx, default=0):
            return params[idx] if idx < len(params) and params[idx] else default

        if final == "m":
            self._sgr(params)
        elif final in "Hf":
            row = max(1, p(0, 1))
            col = max(1, p(1, 1))
            self.cy = min(self.bot_margin, max(self.top_margin, row - 1))
            self.cx = min(self.cols - 1, col - 1)
            self.wrap_pending = False
        elif final == "A":
            self.cy = max(self.top_margin, self.cy - max(1, p(0, 1)))
        elif final == "B":
            self.cy = min(self.bot_margin, self.cy + max(1, p(0, 1)))
        elif final == "C":
            self.cx = min(self.cols - 1, self.cx + max(1, p(0, 1)))
        elif final == "D":
            self.cx = max(0, self.cx - max(1, p(0, 1)))
        elif final == "G":
            self.cx = min(self.cols - 1, max(1, p(0, 1)) - 1)
        elif final == "d":
            self.cy = min(self.bot_margin, max(1, p(0, 1)) - 1)
        elif final == "J":
            self._erase_display(p(0, 0))
        elif final == "K":
            self._erase_line(p(0, 0))
        elif final == "L":
            for _ in range(max(1, p(0, 1))):
                self.grid.pop(self.bot_margin)
                self.grid.insert(self.cy, self._blank_row())
        elif final == "M":
            for _ in range(max(1, p(0, 1))):
                self.grid.pop(self.cy)
                self.grid.insert(self.bot_margin, self._blank_row())
        elif final == "P":
            row = self.grid[self.cy]
            n = max(1, p(0, 1))
            del row[self.cx:self.cx + n]
            row.extend([BLANK] * (self.cols - len(row)))
        elif final == "@":
            row = self.grid[self.cy]
            for _ in range(max(1, p(0, 1))):
                row.insert(self.cx, BLANK)
            del row[self.cols:]
        elif final == "S":
            self._scroll_up(max(1, p(0, 1)))
        elif final == "T":
            self._scroll_down(max(1, p(0, 1)))
        elif final == "r":
            self.top_margin = max(0, p(0, 1) - 1)
            self.bot_margin = min(self.rows - 1, p(1, self.rows) - 1)
            if self.bot_margin <= self.top_margin:
                self.top_margin, self.bot_margin = 0, self.rows - 1
            self.cx = 0
            self.cy = 0
        elif final in "hl" and private:
            for mode in params:
                if mode == 25:
                    self.cursor_visible = (final == "h")
                elif mode == 1049 or mode == 1047 or mode == 47:
                    self._alt_screen(final == "h")
                elif mode == 7:
                    self.alt_saved = None if final == "h" else self.alt_saved
        elif final == "s":
            self.saved_cursor = (self.cx, self.cy, self.fg, self.bg, self.bold)
        elif final == "u":
            self.cx, self.cy, self.fg, self.bg, self.bold = self.saved_cursor

    def _alt_screen(self, enable):
        if enable and self.alt_saved is None:
            self.alt_saved = ([row[:] for row in self.grid], self.cx, self.cy)
            self.grid = [self._blank_row() for _ in range(self.rows)]
            self.cx = self.cy = 0
        elif not enable and self.alt_saved is not None:
            self.grid, self.cx, self.cy = self.alt_saved
            self.alt_saved = None

    def _erase_display(self, mode):
        if mode in (2, 3):
            if mode == 3:
                self.scrollback.clear()
            self.grid = [self._blank_row() for _ in range(self.rows)]
            self.cy = 0
            self.cx = 0
        elif mode == 0:
            row = self.grid[self.cy]
            for i in range(self.cx, self.cols):
                row[i] = BLANK
            for y in range(self.cy + 1, self.rows):
                self.grid[y] = self._blank_row()
        elif mode == 1:
            for y in range(0, self.cy):
                self.grid[y] = self._blank_row()
            row = self.grid[self.cy]
            for i in range(0, min(self.cx + 1, self.cols)):
                row[i] = BLANK

    def _erase_line(self, mode):
        row = self.grid[self.cy]
        if mode == 0:
            for i in range(self.cx, self.cols):
                row[i] = BLANK
        elif mode == 1:
            for i in range(0, min(self.cx + 1, self.cols)):
                row[i] = BLANK
        else:
            self.grid[self.cy] = self._blank_row()

    def _sgr(self, params):
        if not params:
            params = [0]
        i = 0
        while i < len(params):
            code = params[i]
            if code == 0:
                self.fg = None
                self.bg = None
                self.bold = False
                self.underline = False
                self.inverse = False
            elif code == 1:
                self.bold = True
            elif code == 2:
                self.bold = False
            elif code == 4:
                self.underline = True
            elif code == 24:
                self.underline = False
            elif code == 22:
                self.bold = False
            elif code == 7:
                self.inverse = True
            elif code == 27:
                self.inverse = False
            elif 30 <= code <= 37:
                self.fg = code - 30
            elif code == 39:
                self.fg = None
            elif 40 <= code <= 47:
                self.bg = code - 40
            elif code == 49:
                self.bg = None
            elif 90 <= code <= 97:
                self.fg = code - 90 + 8
            elif 100 <= code <= 107:
                self.bg = code - 100 + 8
            elif code in (38, 48):
                target = "fg" if code == 38 else "bg"
                if i + 1 < len(params) and params[i + 1] == 5:
                    if i + 2 < len(params):
                        setattr(self, target, params[i + 2] % 256)
                    i += 2
                elif i + 1 < len(params) and params[i + 1] == 2:
                    if i + 4 < len(params):
                        rgb = (params[i + 2] % 256, params[i + 3] % 256,
                               params[i + 4] % 256)
                        setattr(self, target, rgb)
                    i += 4
            i += 1

    # -- ukuran / tampilan ------------------------------------------------
    def resize(self, cols, rows):
        cols = max(20, cols)
        rows = max(6, rows)
        if cols == self.cols and rows == self.rows:
            return
        for row in self.grid:
            if len(row) < cols:
                row.extend([BLANK] * (cols - len(row)))
            else:
                del row[cols:]
        if rows > len(self.grid):
            while len(self.grid) < rows:
                self.grid.append(self._blank_row())
        else:
            del self.grid[rows:]
        self.cols, self.rows = cols, rows
        self.top_margin, self.bot_margin = 0, rows - 1
        self.cx = min(self.cx, cols - 1)
        self.cy = min(self.cy, rows - 1)
        self._set_winsize()
        try:
            os.kill(self.pid, signal.SIGWINCH)
        except (OSError, TypeError):
            pass

    def restart(self):
        self.close()
        self.grid = [self._blank_row() for _ in range(self.rows)]
        self.scrollback.clear()
        self.alt_saved = None
        self.cx = self.cy = 0
        self.exited = False
        self.exit_note = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._state = "normal"
        self._start_shell()
        self.notify()

    def visible_lines(self):
        """Baris yang sedang tampil (grid + scrollback sesuai offset)."""
        if self.view_offset <= 0:
            return self.grid
        off = min(self.view_offset, len(self.scrollback))
        tail = self.scrollback[len(self.scrollback) - off:]
        head = self.grid[:max(0, self.rows - off)]
        return list(tail) + list(head)

    def scroll(self, delta):
        self.view_offset = max(0, min(len(self.scrollback),
                                      self.view_offset + delta))

    def prompt_cwd(self):
        try:
            return os.readlink("/proc/%d/cwd" % self.pid)
        except OSError:
            return self.cwd

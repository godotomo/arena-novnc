#!/usr/bin/env python3
"""Relay noVNC lewat GitHub Actions.

Dijalankan DI RUNNER GitHub Actions (punya internet bebas). Tugasnya:

  1. menyalakan tunnel cloudflared ke port lokal viewer,
  2. membaca frame JPEG terenkripsi dari branch ``bus`` di repo yang sama,
  3. menyajikannya ke browser lewat tunnel (dekripsi AES-GCM terjadi di browser),
  4. menulis input terenkripsi dari browser kembali ke branch ``bus``.

Kunci AES tidak pernah menyentuh runner: ia hanya ada di fragment URL
(``#k=...``) yang dipegang browser, jadi isi repo publik tetap ciphertext.

Kuota: pembacaan frame memakai ETag sehingga respons 304 (tidak berubah)
tidak memakan kuota. Saat kuota menipis, interval poll otomatis melambat.
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REPO = os.environ.get("RELAY_REPO", "")
TOKEN = os.environ.get("RELAY_TOKEN", "")
BRANCH = os.environ.get("RELAY_BRANCH", "bus")
MINUTES = float(os.environ.get("RELAY_MINUTES", "60"))
PORT = int(os.environ.get("RELAY_PORT", "8080"))
API = "https://api.github.com"

STOP = threading.Event()
STATE = {"frame": None, "seq": 0, "frame_at": 0.0, "remaining": 5000,
         "polls": 0, "hits": 0, "304": 0, "input_puts": 0, "last_viewer": 0.0,
         "bad_input": 0,
         "tunnel": "", "started": time.time(), "note": "booting"}
SHAS = {}
LOCK = threading.Lock()
PRINT_LOCK = threading.Lock()


def log(*parts):
    with PRINT_LOCK:
        print(time.strftime("%H:%M:%S"), *parts, flush=True)


def api(method, path, body=None, extra_headers=None, timeout=30):
    hdrs = {"User-Agent": "novnc-gh-relay",
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + TOKEN,
            "X-GitHub-Api-Version": "2022-11-28"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    if extra_headers:
        hdrs.update(extra_headers)
    req = urllib.request.Request(API + path, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            _budget(resp.headers)
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        _budget(exc.headers)
        return exc.code, exc.read(), dict(exc.headers or {})
    except Exception as exc:  # jaringan runner
        log("api error", method, path, exc)
        return 0, b"", {}


def _budget(headers):
    try:
        STATE["remaining"] = int(headers.get("x-ratelimit-remaining"))
    except (TypeError, ValueError):
        pass


def get_file(name, etag=None):
    hdrs = {"Accept": "application/vnd.github.raw"}
    if etag:
        hdrs["If-None-Match"] = etag
    code, body, h = api("GET", "/repos/%s/contents/%s?ref=%s" % (REPO, name, BRANCH),
                        extra_headers=hdrs)
    return code, body, (h.get("etag") or h.get("Etag"))


def put_file(name, data, message):
    for _ in range(4):
        payload = {"message": message, "branch": BRANCH,
                   "content": base64.b64encode(data).decode()}
        sha = SHAS.get(name)
        if sha:
            payload["sha"] = sha
        code, body, _h = api("PUT", "/repos/%s/contents/%s" % (REPO, name), payload)
        if code in (200, 201):
            try:
                SHAS[name] = json.loads(body.decode())["content"]["sha"]
            except (KeyError, ValueError):
                SHAS.pop(name, None)
            return True
        if code in (409, 422):
            code2, meta, _ = api("GET", "/repos/%s/contents/%s?ref=%s" % (REPO, name, BRANCH))
            try:
                SHAS[name] = json.loads(meta.decode())["sha"]
            except Exception:
                SHAS.pop(name, None)
            time.sleep(0.5)
            continue
        log("put gagal", name, code, body[:160])
        return False
    return False


# ------------------------------------------------------------------ viewer ---
VIEWER = r"""<!doctype html>
<html lang="id"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Desktop (relay)</title>
<style>
 :root { color-scheme: dark; }
 * { box-sizing: border-box; }
 body { margin:0; background:#0b0d10; color:#c8d2dc;
        font:13px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace; overscroll-behavior:none; }
 #bar { display:flex; gap:10px; align-items:center; padding:6px 10px;
        background:#12161b; border-bottom:1px solid #222b34; flex-wrap:wrap; }
 #dot { width:9px;height:9px;border-radius:50%;background:#e0533d; }
 #dot.ok { background:#3fbf60; }
 #bar b { color:#e6edf3; font-weight:600; }
 #bar .sep { color:#3b4753; }
 #wrap { position:relative; width:100%; background:#000; }
 #screen { display:block; width:100%; height:auto; touch-action:none; user-select:none;
           -webkit-user-select:none; background:#000; }
 #hint { position:absolute; inset:0; display:flex; align-items:center; justify-content:center;
         text-align:center; padding:24px; color:#7d8b99; background:rgba(8,10,13,.86); }
 #hint div { max-width:420px; }
 #hint b { color:#dbe6f0; display:block; margin-bottom:6px; font-size:14px; }
 #keys2 { display:flex; gap:6px; padding:6px 10px; background:#10151a;
           border-bottom:1px solid #1e2731; flex-wrap:wrap; }
 #keys2 button { padding:4px 10px; }
 #keys2 button.on { background:#2d5b7a; border-color:#4a8db8; color:#fff; }
 #txt { flex:1 1 180px; min-width:140px; background:#0d1217; color:#dbe6f0;
        border:1px solid #2c3a48; border-radius:6px; padding:5px 8px; font:inherit; }
 #keys { position:absolute; opacity:0; pointer-events:none; width:1px; height:1px; }
 button { background:#1b2530; color:#cfe1f2; border:1px solid #2c3a48; border-radius:6px;
          padding:4px 9px; font:inherit; cursor:pointer; }
 button:active { background:#243343; }
</style></head>
<body>
<div id="bar">
  <span id="dot"></span><b id="state">menyambung…</b>
  <span class="sep">|</span><span id="stats">–</span>
  <span class="sep">|</span><span id="fp">kunci …</span>
  <span class="sep">|</span><button id="kbd">keyboard</button>
  <button id="full">layar penuh</button>
</div>
<div id="keys2">
  <button data-k="0xff1b">Esc</button><button data-k="0xff09">Tab</button>
  <button data-k="0xff08">⌫</button><button data-k="0xff0d">Enter</button>
  <button data-k="0xff51">←</button><button data-k="0xff52">↑</button>
  <button data-k="0xff53">→</button><button data-k="0xff54">↓</button>
  <button data-k="0xffe3" data-mod="1">Ctrl</button>
  <input id="txt" placeholder="ketik di sini → kirim" autocapitalize="off"
         autocomplete="off" spellcheck="false">
  <button id="send">kirim</button>
</div>
<div id="wrap">
  <img id="screen" alt="desktop" draggable="false">
  <div id="hint"><div><b>Menunggu frame pertama…</b>
    Desktop dikirim lewat GitHub (≈1–3 detik per frame). Ketuk layar lalu tekan
    tombol <i>keyboard</i> untuk mengetik.</div></div>
  <input id="keys" autocapitalize="off" autocomplete="off" spellcheck="false">
</div>
<script>
"use strict";
const $ = (id) => document.getElementById(id);
const screen_ = $("screen"), hint = $("hint"), dot = $("dot"), stateEl = $("state"),
      stats = $("stats"), keys = $("keys");
let KEY = null, fpText = "-";
const hex = (location.hash.match(/k=([0-9a-fA-F]+)/) || [])[1];
if (hex && hex.length >= 32) {
  KEY = new Uint8Array(hex.match(/../g).map((h) => parseInt(h, 16))).buffer;
}
let cryptoKey = null;
if (KEY) {
  crypto.subtle.digest("SHA-256", KEY).then((d) => {
    fpText = hexOf(d).slice(0, 8);
    $("fp").textContent = "kunci " + fpText;
  });
  crypto.subtle.importKey("raw", KEY, "AES-GCM", false, ["encrypt", "decrypt"])
    .then((k) => { cryptoKey = k; }).catch(() => {});
} else {
  hint.innerHTML = "<div><b>URL tidak lengkap</b>Kunci (#k=…) hilang. Minta ulang tautannya.</div>";
}

async function enc(obj) {
  if (!cryptoKey) return null;
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt({ name: "AES-GCM", iv },
    cryptoKey, new TextEncoder().encode(JSON.stringify(obj)));
  const out = new Uint8Array(12 + ct.byteLength);
  out.set(iv, 0); out.set(new Uint8Array(ct), 12);
  return out;
}
async function dec(buf) {
  const iv = new Uint8Array(buf.slice(0, 12));
  return JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt(
    { name: "AES-GCM", iv }, cryptoKey, buf.slice(12))));
}

/* ---------------- frame ---------------- */
let seq = 0, frames = 0, bytes = 0, t0 = performance.now(), url = null, lastFrameAt = 0;
async function pumpFrame() {
  try {
    const r = await fetch("/f?after=" + seq, { cache: "no-store" });
    if (r.status === 200) {
      const s = parseInt(r.headers.get("x-seq") || "0", 10);
      const buf = await r.arrayBuffer();
      if (s > seq && buf.byteLength > 64 && cryptoKey) {
        seq = s;
        const plain = await crypto.subtle.decrypt(
          { name: "AES-GCM", iv: new Uint8Array(buf.slice(0, 12)) },
          cryptoKey, buf.slice(12));
        const blob = new Blob([plain], { type: "image/jpeg" });
        if (url) URL.revokeObjectURL(url);
        url = URL.createObjectURL(blob);
        const img = new Image();
        img.onload = () => { screen_.src = url; hint.style.display = "none"; };
        img.src = url;
        frames++; bytes += buf.byteLength; lastFrameAt = Date.now();
        dot.className = "ok"; stateEl.textContent = "tersambung";
      }
    }
  } catch (e) { /* coba lagi */ }
  setTimeout(pumpFrame, 700);
}

/* ---------------- input ---------------- */
const q = [];
let inflight = false, kirimOk = 0, kirimGagal = 0;
const hexOf = (buf) => [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
async function flush() {
  if (inflight || !q.length || !cryptoKey) return;
  inflight = true;
  const batch = q.splice(0, q.length);
  try {
    const body = await enc({ e: batch });
    if (body) {
      const sha = hexOf(await crypto.subtle.digest("SHA-256", body));
      const r = await fetch("/i", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sha, b64: btoa(String.fromCharCode(...body)) }),
        cache: "no-store",
      });
      if (r.status !== 202) { q.unshift(...batch); kirimGagal++; }
      else kirimOk += batch.length;
    }
  } catch (e) { q.unshift(...batch); kirimGagal++; }
  inflight = false;
}
setInterval(flush, 260);
const KS = { Enter: 0xff0d, Backspace: 0xff08, Tab: 0xff09, Escape: 0xff1b,
  ArrowLeft: 0xff51, ArrowUp: 0xff52, ArrowRight: 0xff53, ArrowDown: 0xff54,
  Delete: 0xffff, Home: 0xff50, End: 0xff57, PageUp: 0xff55, PageDown: 0xff56,
  Shift: 0xffe1, Control: 0xffe3, Alt: 0xffe9, Meta: 0xffeb, Insert: 0xff63,
  F1: 0xffbe, F2: 0xffbf, F3: 0xffc0, F4: 0xffc1, F5: 0xffc2, F6: 0xffc3 };
function keysym(e) {
  if (e.key === " ") return 0x20;
  if (typeof e.key === "string" && e.key.length === 1) {
    const c = e.key.codePointAt(0);
    return c < 128 ? c : 0x01000000 + c;
  }
  return KS[e.key] || null;
}
const surface = () => $("wrap");
function coords(ev) {
  const r = screen_.getBoundingClientRect();
  const W = screen_.naturalWidth || 1440, H = screen_.naturalHeight || 900;
  const x = Math.min(W - 1, Math.max(0, Math.round((ev.clientX - r.left) / r.width * W)));
  const y = Math.min(H - 1, Math.max(0, Math.round((ev.clientY - r.top) / r.height * H)));
  return [x, y];
}
let mask = 0;
function push(ev) { q.push(ev); }
surface().addEventListener("pointerdown", (ev) => {
  surface().setPointerCapture(ev.pointerId);
  mask |= ev.button === 2 ? 4 : (ev.button === 1 ? 2 : 1);
  const [x, y] = coords(ev); push(["p", mask, x, y]);
  ev.preventDefault();
});
surface().addEventListener("pointermove", (ev) => {
  if (!mask) return;
  const [x, y] = coords(ev); push(["p", mask, x, y]);
});
["pointerup", "pointercancel"].forEach((t) => surface().addEventListener(t, (ev) => {
  const [x, y] = coords(ev); mask = 0; push(["p", 0, x, y]);
}));
surface().addEventListener("contextmenu", (ev) => ev.preventDefault());
surface().addEventListener("wheel", (ev) => {
  ev.preventDefault();
  const [x, y] = coords(ev);
  const b = ev.deltaY < 0 ? 8 : 16;
  push(["p", mask | b, x, y]); push(["p", mask, x, y]);
}, { passive: false });
let kbd = 0;
function tap(ks) { push(["k", 1, ks]); push(["k", 0, ks]); kbd++; }
const CH = { "\n": 0xff0d, "\r": 0xff0d, "\t": 0xff09, "\b": 0xff08, "\x7f": 0xff08 };
function charKeysym(ch) {
  if (CH[ch] !== undefined) return CH[ch];
  const c = ch.codePointAt(0);
  return c < 128 ? c : 0x01000000 + c;
}
/* Jalur utama: teks yang benar-benar masuk ke <input> tersembunyi.
   Ini menangani keyboard virtual HP (Android mengirim key="Unidentified"). */
keys.addEventListener("input", () => {
  const v = keys.value;
  keys.value = "";
  for (const ch of v) tap(charKeysym(ch));
});
keys.addEventListener("beforeinput", (ev) => {
  if (ev.inputType === "deleteContentBackward") { tap(0xff08); ev.preventDefault(); }
  else if (ev.inputType === "insertLineBreak" || ev.inputType === "insertParagraph") {
    tap(0xff0d); ev.preventDefault();
  }
});
/* Jalur tombol khusus + keyboard fisik. */
document.addEventListener("keydown", (ev) => {
  if (document.activeElement === txt) return;   // ditangani #txt sendiri
  const printable = typeof ev.key === "string" && ev.key.length === 1;
  if (printable && document.activeElement === keys) return; // ditangani `input`
  const k = keysym(ev);
  if (k === null) { stats.dataset.unmapped = (ev.key || "?"); return; }
  push(["k", 1, k]); kbd++;
  ev.preventDefault();
}, true);
document.addEventListener("keyup", (ev) => {
  if (document.activeElement === txt) return;
  const printable = typeof ev.key === "string" && ev.key.length === 1;
  if (printable && document.activeElement === keys) return;
  const k = keysym(ev);
  if (k === null) return;
  push(["k", 0, k]);
  ev.preventDefault();
}, true);
$("kbd").addEventListener("click", () => { keys.value = ""; keys.focus(); });
const txt = $("txt");
function sendText(withEnter) {
  const v = txt.value;
  txt.value = "";
  for (const ch of v) tap(charKeysym(ch));
  if (withEnter) tap(0xff0d);
}
$("send").addEventListener("mousedown", (ev) => ev.preventDefault());
$("send").addEventListener("click", () => sendText(false));
txt.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") { sendText(true); ev.preventDefault(); }
}, true);
/* diagnostik: viewer melapor ke relay supaya bisa dicek dari sisi sandbox */
let lastErr = "-";
window.addEventListener("error", (e) => { lastErr = String(e.message).slice(0, 80); });
setInterval(() => {
  const body = JSON.stringify({
    kbd, ok: kirimOk, bad: kirimGagal, q: q.length, fp: fpText,
    focusKeys: document.activeElement === keys, lastErr,
    w: innerWidth, h: innerHeight, ua: (navigator.userAgent || "").slice(0, 70),
  });
  fetch("/d", { method: "POST", body, cache: "no-store" }).catch(() => {});
}, 3000);
document.querySelectorAll("#keys2 button[data-k]").forEach((btn) => {
  btn.addEventListener("mousedown", (ev) => ev.preventDefault());
  btn.addEventListener("click", () => {
    const ks = parseInt(btn.dataset.k, 16);
    if (btn.dataset.mod) {
      const on = btn.classList.toggle("on");
      push(["k", on ? 1 : 0, ks]);
      return;
    }
    tap(ks);
    if (btn.dataset.k === "0xff0d") keys.focus();
  });
});
$("full").addEventListener("click", () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen().catch(() => {});
});
surface().addEventListener("pointerdown", () => { keys.value = ""; keys.focus(); });

/* ---------------- status ---------------- */
setInterval(() => {
  const secs = (performance.now() - t0) / 1000;
  const kbps = frames ? Math.round(bytes / 1024 / Math.max(secs, 1)) : 0;
  const age = lastFrameAt ? Math.round((Date.now() - lastFrameAt) / 100) / 10 : null;
  stats.textContent = "frame " + frames + " · " + (kbps) + " KB/s · tombol " + kbd +
    " · terkirim " + kirimOk + (kirimGagal ? " · gagal " + kirimGagal : "") +
    (age !== null ? " · umur " + age + "s" : "") + (q.length ? " · antre " + q.length : "");
  if (lastFrameAt && Date.now() - lastFrameAt > 12000) {
    dot.className = ""; stateEl.textContent = "menunggu…";
  }
}, 1000);

pumpFrame();
</script>
</body></html>
"""


def viewer_html():
    return VIEWER


# ------------------------------------------------------------------- srv -----
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            STATE["last_viewer"] = time.time()
            return self._send(200, viewer_html().encode(), "text/html; charset=utf-8")
        if path == "/f":
            STATE["last_viewer"] = time.time()
            after = 0
            m = re.search(r"after=(\d+)", self.path)
            if m:
                after = int(m.group(1))
            with LOCK:
                frame, seq = STATE["frame"], STATE["seq"]
            if frame is None or seq <= after:
                return self._send(200, b"", "application/octet-stream",
                                  {"X-Seq": str(seq), "X-Empty": "1"})
            return self._send(200, frame, "image/jpeg", {"X-Seq": str(seq)})
        if path == "/h":
            with LOCK:
                view = dict(STATE)
            view.pop("frame", None)
            view["uptime"] = round(time.time() - STATE["started"])
            return self._send(200, json.dumps(view).encode(), "application/json")
        return self._send(404, b"tidak ada")

    def do_POST(self):  # noqa: N802
        path = self.path.split("?")[0]
        length = int(self.headers.get("content-length") or 0)
        body = self.rfile.read(length) if length else b""
        if path == "/d":
            STATE["last_viewer"] = time.time()
            try:
                STATE["viewer"] = json.loads(body)
            except Exception:
                STATE["viewer"] = {"raw": body[:120].decode("utf-8", "replace")}
            return self._send(202, b'{"ok":1}', "application/json")
        if path == "/i":
            STATE["last_viewer"] = time.time()
            try:
                env = json.loads(body or b"{}")
                raw = base64.b64decode(env.get("b64") or "", validate=True)
                good = raw and hashlib.sha256(raw).hexdigest() == env.get("sha")
            except Exception as exc:
                log("input rusak:", exc)
                raw, good = b"", False
            if not good:
                STATE["bad_input"] = STATE.get("bad_input", 0) + 1
                return self._send(409, b'{"error":"sha"}', "application/json")
            with LOCK:
                PENDING.append(raw)
            return self._send(202, b'{"ok":1}', "application/json")
        return self._send(404, b"tidak ada")


PENDING = []


def input_flusher():
    # Satu blob aktif sampai bridge mengakuinya; jangan timpa input yang
    # belum dibaca. Blob terenkripsi tidak bisa digabung oleh runner.
    while not STOP.is_set():
        with LOCK:
            blob = PENDING[0] if PENDING else None
        if blob is None:
            STOP.wait(0.5)
            continue
        digest = hashlib.sha256(blob).hexdigest()
        STATE["input_digest"] = digest
        STATE["input_queue"] = len(PENDING)
        # GitHub raw dapat mentranskode byte biner kecil sebagai teks.
        # ASCII Base64 menjaga ciphertext tetap identik di setiap hop.
        wire = b"v1:" + base64.b64encode(blob)
        if not put_file("in.bin", wire, "input dari viewer"):
            STATE["note"] = "input gagal ditulis; mencoba lagi"
            STOP.wait(2)
            continue
        STATE["input_puts"] += 1
        STATE["note"] = "menunggu konfirmasi input"
        while not STOP.wait(0.8):
            code, body, _ = get_file("ack.txt")
            STATE["ack_http"] = code
            ack = body.decode("ascii", "ignore").strip() if code == 200 else ""
            STATE["ack_digest"] = ack
            if ack in ("ok:" + digest, "bad:" + digest):
                with LOCK:
                    if PENDING and PENDING[0] == blob:
                        PENDING.pop(0)
                STATE["note"] = "input diterapkan" if ack.startswith("ok:") else "input ditolak bridge"
                if ack.startswith("bad:"):
                    STATE["bridge_rejected"] = STATE.get("bridge_rejected", 0) + 1
                break


def frame_poller():
    etag = None
    while not STOP.is_set():
        idle = time.time() - STATE["last_viewer"] > 20
        interval = 1.2 if STATE["remaining"] > 500 else 4.0
        if idle:
            time.sleep(1.5)
            continue
        code, body, etag = get_file("frame.bin", etag)
        STATE["polls"] += 1
        if code == 200 and body:
            with LOCK:
                STATE["frame"] = body
                STATE["seq"] += 1
                STATE["frame_at"] = time.time()
            STATE["hits"] += 1
            STATE["note"] = "frame %d (%d B)" % (STATE["hits"], len(body))
            interval = 0.6
        elif code == 304:
            STATE["304"] += 1
        elif code == 404:
            time.sleep(1.0)
        time.sleep(interval)


def status_loop():
    while not STOP.is_set():
        time.sleep(20)
        info = {
            "url": STATE["tunnel"],
            "seq": STATE["seq"], "frames": STATE["hits"], "polls": STATE["polls"],
            "not_modified": STATE["304"], "input_puts": STATE["input_puts"],
            "remaining": STATE["remaining"], "note": STATE["note"],
            "bad_input": STATE.get("bad_input", 0),
            "input_digest": STATE.get("input_digest"), "ack_digest": STATE.get("ack_digest"),
            "ack_http": STATE.get("ack_http"), "input_queue": len(PENDING),
            "probe": STATE.get("probe"), "bridge_rejected": STATE.get("bridge_rejected", 0),
            "viewer": STATE.get("viewer"),
            "uptime": round(time.time() - STATE["started"]),
        }
        put_file("status.json", json.dumps(info, indent=1).encode(), "status relay")


CF_LINES = []


def start_tunnel(attempts=3):
    """Nyalakan cloudflared quick tunnel, ambil URL-nya, simpan log untuk diagnosis."""
    for attempt in range(1, attempts + 1):
        log("cloudflared percobaan %d/%d" % (attempt, attempts))
        proc = subprocess.Popen(
            ["/tmp/cloudflared", "tunnel", "--url", "http://127.0.0.1:%d" % PORT,
             "--no-autoupdate", "--protocol", "http2", "--loglevel", "info"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        url = None
        deadline = time.time() + 90
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    log("cloudflared berhenti, rc=%s" % proc.returncode)
                    break
                time.sleep(0.05)
                continue
            log("[cf]", line.rstrip())
            CF_LINES.append(line.rstrip())
            if len(CF_LINES) > 200:
                del CF_LINES[:100]
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m:
                url = m.group(0)
                break
        if url:
            def drain():
                for line in proc.stdout:
                    CF_LINES.append(line.rstrip())
                    if len(CF_LINES) > 400:
                        del CF_LINES[:200]
                    if "ERR" in line:
                        log("[cf]", line.rstrip())

            threading.Thread(target=drain, daemon=True).start()
            return proc, url
        try:
            proc.terminate()
        except Exception:
            pass
        put_file("cf.log", ("\n".join(CF_LINES[-60:]) or "kosong").encode(),
                 "log cloudflared gagal")
        time.sleep(8)
    return None, None


def main():
    if not REPO or not TOKEN:
        log("RELAY_REPO / RELAY_TOKEN kosong")
        return 2
    log("relay mulai", REPO, "branch", BRANCH, "menit", MINUTES)
    put_file("log.txt", ("relay mulai %s\n" % time.strftime("%Y-%m-%d %H:%M:%SZ",
                                                           time.gmtime())).encode(), "relay log")

    threading.Thread(target=frame_poller, daemon=True).start()
    threading.Thread(target=input_flusher, daemon=True).start()
    threading.Thread(target=status_loop, daemon=True).start()

    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log("viewer lokal di :%d" % PORT)

    proc, url = start_tunnel()
    STATE["tunnel"] = url or ""
    if not url:
        log("tunnel gagal")
        put_file("status.json", json.dumps({
            "error": "tunnel gagal", "state": "gagal",
            "detail": CF_LINES[-25:],
        }, indent=1).encode(), "status gagal")
        return 3
    log("URL tunnel:", url)
    # self-test lewat tunnel (runner punya internet)
    ok = False
    for _ in range(12):
        try:
            with urllib.request.urlopen(url + "/h", timeout=15) as r:
                if r.status == 200:
                    ok = True
                    break
        except Exception as exc:
            log("self-test:", exc)
        time.sleep(4)
    put_file("status.json", json.dumps({
        "url": url, "selftest": ok, "branch": BRANCH,
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "minutes": MINUTES,
    }, indent=1).encode(), "status relay")
    log("self-test:", ok)
    if ok and os.environ.get("RELAY_PROBE") == "1":
        code, envelope, _ = get_file("probe.json")
        if code == 200:
            try:
                req = urllib.request.Request(url + "/i", data=envelope,
                    headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(req, timeout=20) as response:
                    STATE["probe"] = "HTTP %d" % response.status
            except Exception as exc:
                STATE["probe"] = "gagal: " + type(exc).__name__
        else:
            STATE["probe"] = "fixture HTTP %d" % code

    deadline = time.time() + MINUTES * 60
    while time.time() < deadline and proc.poll() is None:
        time.sleep(3)
    STOP.set()
    proc.terminate()
    put_file("status.json", json.dumps({
        "url": url, "state": "selesai", "frames": STATE["hits"],
        "uptime": round(time.time() - STATE["started"]),
    }).encode(), "status selesai")
    log("relay selesai")
    return 0


if __name__ == "__main__":
    sys.exit(main())

// Uji jalur input viewer tanpa browser: ambil <script> dari relay_server.py,
// jalankan di atas DOM tiruan, lalu dekripsi body POST /i dengan kunci relay.
//
//   node runtime/tools/gh_relay/viewer_selftest.mjs
import { readFileSync } from "node:fs";
import { webcrypto, createHash } from "node:crypto";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..", "..");
const py = readFileSync(join(here, "relay_server.py"), "utf8");
const viewer = py.split('VIEWER = r"""')[1].split('"""')[0];
const code = viewer.split("<script>")[1].split("</script>")[0];
const keyHex = readFileSync(join(root, "runtime", "log", "relay.key"), "utf8").trim();
const keyBytes = Uint8Array.from(keyHex.match(/../g).map((h) => parseInt(h, 16)));

const handlers = {};
const docHandlers = {};
const posted = [];
const els = {};
const intervals = [];

function el(id) {
  if (!els[id]) {
    const e = {
      id, value: "", dataset: {}, style: {}, handlers: (handlers[id] = {}),
      addEventListener(t, f) { (this.handlers[t] ||= []).push(f); },
      focus() { globalThis.document.activeElement = e; },
      setPointerCapture() {}, releasePointerCapture() {},
      getBoundingClientRect() { return { left: 0, top: 0, width: 1440, height: 900 }; },
      classList: { toggle: () => true, add() {}, remove() {} },
      naturalWidth: 1440, naturalHeight: 900,
    };
    els[id] = e;
  }
  return els[id];
}

const doc = {
  activeElement: null,
  getElementById: el,
  addEventListener(t, f) { docHandlers[t] = f; },
  querySelectorAll: (selector) => selector === "#keys2 button[data-k]" ? [el("special")] : [el("special"), el("send")],
  documentElement: { requestFullscreen: async () => {} },
  fullscreenElement: null,
  exitFullscreen: async () => {},
};

const fakeFetch = async (url, opts) => {
  if (String(url).startsWith("/i")) posted.push(String(opts.body));
  return { status: 202, headers: { get: () => "0" }, arrayBuffer: async () => new ArrayBuffer(0) };
};

const def = (name, value) =>
  Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
def("crypto", webcrypto);
def("location", { hash: "#k=" + keyHex });
def("document", doc);
def("fetch", fakeFetch);
def("Image", class { set src(_v) { setTimeout(() => this.onload && this.onload(), 0); } });
def("window", { addEventListener() {} });
def("navigator", { userAgent: "selftest" });
def("innerWidth", 1280);
def("innerHeight", 800);
def("setInterval", (fn) => { intervals.push(fn); return intervals.length; });

new Function(code)();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
await sleep(40);                    // biarkan importKey selesai
intervals.forEach((fn) => fn());

// 1. keyboard virtual HP: hanya memicu event `input` (tanpa keydown)
const keys = el("keys");
doc.activeElement = keys;
keys.value = "ls\n";
keys.handlers.input[0]();
intervals.forEach((fn) => fn());
await sleep(80);
intervals.forEach((fn) => fn());
await sleep(80);

// Jalur kotak teks + tombol kirim: tombol kirim bukan tombol data-k.
el("special").dataset.k = "0xff1b";
el("txt").value = "ps aux";
for (const fn of el("send").handlers.click) fn({});
intervals.forEach((fn) => fn());
await sleep(80);

// 2. keyboard fisik: Enter lewat keydown
docHandlers.keydown({ key: "Enter", preventDefault() {} });
intervals.forEach((fn) => fn());
await sleep(80);

if (!posted.length) {
  console.log("GAGAL: tidak ada POST /i");
  process.exit(1);
}
const aesKey = await webcrypto.subtle.importKey("raw", keyBytes, "AES-GCM", false, ["decrypt"]);
const keysyms = [];
let shaOk = 0;
for (const raw of posted) {
  const env = JSON.parse(raw);                       // {sha, b64} dari viewer
  const ct = new Uint8Array(Buffer.from(env.b64, "base64"));
  const own = createHash("sha256").update(Buffer.from(ct)).digest("hex");
  if (own === env.sha) shaOk++;                      // logika verifikasi relay
  await verifyBatch(ct);
}
async function verifyBatch(ct) {
  const plain = new TextDecoder().decode(await webcrypto.subtle.decrypt(
    { name: "AES-GCM", iv: ct.slice(0, 12) }, aesKey, ct.slice(12)));
  for (const e of JSON.parse(plain).e) if (e[0] === "k" && e[1] === 1) keysyms.push(e[2]);
}
const expect = [108, 115, 0xff0d, 112, 115, 32, 97, 117, 120, 0xff0d];   // l, s, Enter(\n), Enter(keydown)
const ok = JSON.stringify(keysyms) === JSON.stringify(expect) && shaOk === posted.length;
console.log("POST /i         :", posted.length, "batch, sha cocok", shaOk, "/", posted.length);
console.log("keysyms terkirim:", keysyms.map((k) => k.toString(16)).join(" "));
console.log("diharapkan      :", expect.map((k) => k.toString(16)).join(" "));
console.log(ok ? "LULUS: jalur input viewer benar" : "GAGAL: keysym tidak sesuai");
process.exit(ok ? 0 : 1);

#!/usr/bin/env python3
"""Uji POST rusak, antrean multi-batch, ACK, RFB dan terminal sungguhan lokal."""
import base64
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

sys.path.insert(0, str(Path(__file__).resolve().parent))
import relay_server as rs
from sandbox_bridge import RfbBridge, apply_events

runtime = Path(__file__).resolve().parents[2]
marker = runtime / 'log' / 'relay-e2e-marker'
marker.unlink(missing_ok=True)
key = AESGCM.generate_key(bit_length=256)
aes = AESGCM(key)
bus = {}
lock = threading.Lock()
written = []
def put(name, blob, message):
    with lock:
        bus[name] = blob
        if name == 'in.bin': written.append(blob)
    return True
def get(name, etag=None):
    with lock: b = bus.get(name)
    return (200, b, None) if b is not None else (404, b'', None)
rs.put_file, rs.get_file = put, get
rs.PENDING.clear()
server = rs.ThreadingHTTPServer(('127.0.0.1', 0), rs.Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
threading.Thread(target=rs.input_flusher, daemon=True).start()
proc = subprocess.Popen([sys.executable, '-m', 'desktop', '--host', '127.0.0.1', '--port', '15901'],
                        cwd=runtime, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
bridge = RfbBridge('127.0.0.1', 15901, lambda *args: None)
second = RfbBridge('127.0.0.1', 15901, lambda *args: None)
try:
    for _ in range(60):
        try:
            bridge.connect(); break
        except OSError: time.sleep(.1)
    else: raise AssertionError('desktop tidak mulai')
    second.connect()
    time.sleep(.5)
    assert bridge.running and second.running, 'dua klien saling memutus'
    def post(body):
        req = urllib.request.Request('http://127.0.0.1:%d/i' % server.server_port, data=body,
                                     headers={'Content-Type':'application/json'}, method='POST')
        try:
            with urllib.request.urlopen(req, timeout=4) as r: return r.status
        except urllib.error.HTTPError as e: return e.code
    command = 'printf relay_e2e_ok > ' + str(marker) + '\n'
    chunks = [command[:len(command)//2], command[len(command)//2:]]
    blobs = []
    for chunk in chunks:
        evs = []
        for c in chunk:
            ks = 0xff0d if c == '\n' else ord(c)
            evs.extend([['k', 1, ks], ['k', 0, ks]])
        # Regresi: event null tidak membatalkan event valid yang menyusul.
        evs.insert(2, ['k', 1, None])
        iv = os.urandom(12)
        blob = iv + aes.encrypt(iv, json.dumps({'e': evs}).encode(), None)
        env = json.dumps({'sha': hashlib.sha256(blob).hexdigest(),
                          'b64': base64.b64encode(blob).decode()}).encode()
        assert post(env[:len(env)//2]) == 409
        assert post(env) == 202
        blobs.append(blob)
    # Tidak boleh menimpa batch pertama sebelum ACK.
    end = time.monotonic() + 10
    while not written and time.monotonic() < end: time.sleep(.05)
    assert written == [b'v1:' + base64.b64encode(blobs[0])], 'batch pertama hilang'
    time.sleep(1)
    assert written == [b'v1:' + base64.b64encode(blobs[0])], 'batch ditimpa sebelum ACK'
    for blob in blobs:
        end = time.monotonic() + 10
        while time.monotonic() < end:
            with lock: current = bus.get('in.bin')
            if current == b'v1:' + base64.b64encode(blob): break
            time.sleep(.05)
        else: raise AssertionError('batch tidak muncul')
        events = json.loads(aes.decrypt(blob[:12], blob[12:], None))['e']
        assert len(apply_events(bridge, events)) == len(events)-1
        put('ack.txt', ('ok:' + hashlib.sha256(blob).hexdigest()).encode(), '')
    end = time.monotonic() + 10
    while not marker.exists() and time.monotonic() < end: time.sleep(.05)
    assert marker.read_text() == 'relay_e2e_ok', 'terminal tidak menerima perintah'
    # Perubahan desktop harus muncul pada kedua sesi; keduanya masih dapat
    # mengirim input setelah klien kedua tersambung.
    for c in "echo MULTICLIENT_TEST\n":
        ks = 0xff0d if c == "\n" else ord(c)
        second.key(True, ks); second.key(False, ks)
    for client in (bridge, second):
        before = client.frames
        client.request(full=True)
        end = time.monotonic() + 5
        while client.frames <= before and time.monotonic() < end: time.sleep(.05)
        assert client.running and client.frames > before, 'frame klien kedua gagal'
    print('LULUS: dua klien RFB tetap tersambung dan menerima frame')
    print('LULUS: body terpotong ditolak, dua batch berurutan, event null diabaikan, perintah RFB dieksekusi')
finally:
    rs.STOP.set()
    bridge.close()
    second.close()
    server.shutdown()
    proc.terminate()
    proc.wait(timeout=10)
    marker.unlink(missing_ok=True)

#!/usr/bin/env python3
"""Proxy lokal untuk preview E2B privat (menyuntikkan e2b-traffic-access-token).

Sandbox dengan "private traffic" menolak 403 setiap request yang tidak membawa
header `e2b-traffic-access-token`, dan browser TIDAK bisa menyetel header untuk
navigasi biasa maupun WebSocket. Proxy ini jalan di komputer Anda, meneruskan
HTTP + WebSocket ke preview sandbox sambil menambahkan header tersebut.

Pakai (di laptop/VPS Anda, bukan di dalam sandbox):

    export E2B_SANDBOX_ID=ipamgec7jl4v1vkvzgkc0
    export E2B_TRAFFIC_ACCESS_TOKEN=<token dari platform/SDK>
    python3 e2b-preview-proxy.py --port 8080

lalu buka di browser:

    http://127.0.0.1:8080/vnc.html?autoconnect=true&resize=scale&reconnect=true&reconnect_delay=2000&path=

Tanpa dependensi (stdlib saja). Token tidak pernah ditulis ke log.
"""
import argparse
import os
import select
import socket
import ssl
import sys
import threading

HOP_BY_HOP = {b"proxy-connection"}


def read_head(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(65536)
        if not chunk:
            return None, b""
        data += chunk
        if len(data) > 1 << 20:
            return None, b""
    head, _, rest = data.partition(b"\r\n\r\n")
    return head, rest


def rewrite(head, host_header, token):
    lines = head.split(b"\r\n")
    out = [lines[0]]
    for line in lines[1:]:
        if not line:
            continue
        name = line.split(b":", 1)[0].strip().lower()
        if name in (b"host", b"e2b-traffic-access-token") or name in HOP_BY_HOP:
            continue
        out.append(line)
    out.append(b"Host: " + host_header.encode())
    out.append(b"e2b-traffic-access-token: " + token.encode())
    return b"\r\n".join(out) + b"\r\n\r\n"


def pipe(a, b):
    sockets = [a, b]
    try:
        while True:
            readable, _, _ = select.select(sockets, [], [], 120)
            if not readable:
                return
            for sock in readable:
                other = b if sock is a else a
                try:
                    data = sock.recv(65536)
                except OSError:
                    return
                if not data:
                    return
                try:
                    other.sendall(data)
                except OSError:
                    return
    finally:
        for sock in (a, b):
            try:
                sock.close()
            except OSError:
                pass


def handle(client, args, host_header):
    try:
        head, rest = read_head(client)
        if head is None:
            client.close()
            return
        upstream = socket.create_connection((args.target_host, args.target_port), timeout=15)
        if args.tls:
            ctx = ssl.create_default_context()
            upstream = ctx.wrap_socket(upstream, server_hostname=args.target_host)
        upstream.sendall(rewrite(head, host_header, args.token) + rest)
        pipe(client, upstream)
    except OSError as exc:
        print(f"[proxy] koneksi gagal: {exc}", flush=True)
        try:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            client.close()
        except OSError:
            pass


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8080, help="port lokal (default 8080)")
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--sandbox-id", default=os.environ.get("E2B_SANDBOX_ID", ""))
    ap.add_argument("--target-port", type=int, default=6080,
                    help="port di sandbox yang dipreview (default 6080)")
    ap.add_argument("--target-host", default=None,
                    help="override host tujuan (default <port>-<sandboxId>.e2b.app)")
    ap.add_argument("--token", default=os.environ.get("E2B_TRAFFIC_ACCESS_TOKEN", ""))
    ap.add_argument("--plain", action="store_true",
                    help="tanpa TLS (untuk uji lokal ke websockify)")
    args = ap.parse_args()

    if not args.target_host:
        if not args.sandbox_id:
            ap.error("butuh --sandbox-id atau env E2B_SANDBOX_ID")
        args.target_host = f"{args.target_port}-{args.sandbox_id}.e2b.app"
    args.tls = not args.plain
    if not args.token:
        print("[proxy] PERINGATAN: token kosong, request kemungkinan ditolak 403",
              flush=True)

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.bind, args.port))
    srv.listen(32)
    host_header = args.target_host
    print(f"[proxy] http://{args.bind}:{args.port}  ->  "
          f"{'https' if args.tls else 'http'}://{host_header}", flush=True)
    print("[proxy] buka: "
          f"http://{args.bind}:{args.port}/vnc.html?autoconnect=true&resize=scale"
          "&reconnect=true&reconnect_delay=2000&path=", flush=True)
    try:
        while True:
            client, _ = srv.accept()
            threading.Thread(target=handle, args=(client, args, host_header),
                             daemon=True).start()
    except KeyboardInterrupt:
        print("\n[proxy] berhenti", flush=True)
    finally:
        srv.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

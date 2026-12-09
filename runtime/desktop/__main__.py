"""Entry point: jalankan desktop + server RFB di dalam sandbox."""
import argparse
import asyncio
import signal
import sys

from .rfb import RFBServer
from .wm import Desktop


async def run(args):
    desktop = Desktop(args.width, args.height)
    server = RFBServer(desktop, args.host, args.port,
                       loop_interval=1.0 / max(1, args.fps))
    await server.start()
    print(f"desktop siap {args.width}x{args.height}; RFB di "
          f"{args.host}:{args.port} (fps max {args.fps})", flush=True)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    await stop.wait()

    for win in list(desktop.windows):
        try:
            win.app.close()
        except Exception:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="Desktop sandbox via noVNC")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5900)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--fps", type=int, default=25)
    args = parser.parse_args(argv)
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

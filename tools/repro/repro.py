"""Does one client connection reset during accept() kill the listener of a
default (Proactor) asyncio server on Windows?

Runs on an ephemeral 127.0.0.1 port only. Never touches the dashboard stack.

Usage: repro.py [seconds] [normal_threads] [rst_threads] [loop] [rst_delay_ms]
  loop: proactor (Windows default) | selector
  rst_delay_ms: max delay between sending the request and aborting (models an
                aborted proxied request; 0 = abort immediately)
"""
import asyncio
import random
import socket
import struct
import sys
import threading
import time

HOST = "127.0.0.1"
REQ = b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n"
RESP = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}"

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 30
NORMAL_THREADS = int(sys.argv[2]) if len(sys.argv) > 2 else 3
RST_THREADS = int(sys.argv[3]) if len(sys.argv) > 3 else 3
LOOP_KIND = (sys.argv[4] if len(sys.argv) > 4 else "proactor").lower()
RST_DELAY_MS = float(sys.argv[5]) if len(sys.argv) > 5 else 0.0

stats = {"served": 0, "normal": 0, "rst": 0}
stop = threading.Event()
events = []


async def handle(reader, writer):
    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            while True:  # drain headers
                more = await reader.readline()
                if more in (b"\r\n", b"\n", b""):
                    break
            await asyncio.sleep(0.002)
            writer.write(RESP)
            await writer.drain()
            stats["served"] += 1
    except OSError:
        pass
    finally:
        writer.close()


def normal_client(port):
    """Well-behaved keep-alive client (what a proxy does on a normal poll)."""
    while not stop.is_set():
        try:
            with socket.create_connection((HOST, port), timeout=5) as s:
                s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                for _ in range(20):
                    s.sendall(REQ)
                    head = b""
                    while b"\r\n\r\n" not in head:
                        chunk = s.recv(4096)
                        if not chunk:
                            raise ConnectionError
                        head += chunk
                    stats["normal"] += 1
        except OSError:
            time.sleep(0.01)


def rst_client(port):
    """Client that sends a request and aborts with RST (an aborted proxied
    request: request bytes already on the wire, socket destroyed)."""
    while not stop.is_set():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        # SO_LINGER {on, 0}: close() sends RST instead of FIN.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        try:
            s.connect((HOST, port))
            s.sendall(REQ)
            stats["rst"] += 1
            if RST_DELAY_MS:
                time.sleep(random.uniform(0, RST_DELAY_MS) / 1000.0)
        except OSError:
            time.sleep(0.002)
        finally:
            s.close()


def probe(port):
    """One fresh connection + one request, as a browser poll would do."""
    try:
        with socket.create_connection((HOST, port), timeout=3) as s:
            s.sendall(REQ)
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = s.recv(4096)
                if not chunk:
                    return f"connected but no response (got {head[:40]!r})"
                head += chunk
            return True
    except OSError as exc:
        return f"{type(exc).__name__}: {exc}"


async def main():
    loop = asyncio.get_running_loop()
    print("event loop:", type(loop).__name__, flush=True)

    def on_error(loop, context):
        exc = context.get("exception")
        events.append(f"{context.get('message')} :: {exc!r}")

    loop.set_exception_handler(on_error)
    server = await asyncio.start_server(handle, HOST, 0)
    port = server.sockets[0].getsockname()[1]
    print("listening on port", port, flush=True)

    threads = [threading.Thread(target=normal_client, args=(port,), daemon=True)
               for _ in range(NORMAL_THREADS)]
    threads += [threading.Thread(target=rst_client, args=(port,), daemon=True)
                for _ in range(RST_THREADS)]
    for t in threads:
        t.start()

    t0 = time.time()
    verdict = "LISTENER ALIVE for the whole run"
    while time.time() - t0 < SECONDS:
        await asyncio.sleep(0.1)
        state = await loop.run_in_executor(None, probe, port)
        if state is not True:
            verdict = f"LISTENER DEAD after {time.time() - t0:.1f}s -> {state}"
            break
    stop.set()
    print(verdict, flush=True)
    for e in dict.fromkeys(events):
        print("  loop log:", e)
    print("process alive:", True, "| server.is_serving():", server.is_serving(),
          "| stats:", stats, flush=True)
    server.close()


if LOOP_KIND == "selector":
    # loop_factory must be chosen BEFORE the loop exists (a policy set inside
    # the coroutine is too late: asyncio.run has already built the loop).
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
else:
    asyncio.run(main())

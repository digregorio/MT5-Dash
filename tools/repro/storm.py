"""Client load for the uvicorn loop-flag test.

Sends well-behaved requests + aborted (RST) connections at a throwaway local
port and counts whether a fresh GET /health still gets answered.

Usage: storm.py PORT SECONDS
"""
import http.client
import socket
import struct
import sys
import threading
import time

PORT = int(sys.argv[1])
SECONDS = float(sys.argv[2])
HOST = "127.0.0.1"
REQ = b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: keep-alive\r\n\r\n"

stop = threading.Event()
stats = {"normal": 0, "rst": 0}


def get_health():
    """One fresh connection + one request, exactly like the dashboard poll."""
    conn = http.client.HTTPConnection(HOST, PORT, timeout=3)
    try:
        conn.request("GET", "/health")
        resp = conn.getresponse()
        resp.read()
        return resp.status
    finally:
        conn.close()


def normal_client():
    while not stop.is_set():
        try:
            with socket.create_connection((HOST, PORT), timeout=5) as s:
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


def rst_client():
    """Aborted proxied request: request on the wire, socket destroyed."""
    while not stop.is_set():
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        try:
            s.connect((HOST, PORT))
            s.sendall(REQ)
            stats["rst"] += 1
            time.sleep(0.005)
        except OSError:
            time.sleep(0.002)
        finally:
            s.close()


threads = [threading.Thread(target=normal_client, daemon=True) for _ in range(4)]
threads += [threading.Thread(target=rst_client, daemon=True) for _ in range(2)]
for t in threads:
    t.start()

t0 = time.time()
ok = failed = 0
consecutive_failures = 0
first_failure = None
while time.time() - t0 < SECONDS and consecutive_failures < 3:
    try:
        status = get_health()
        failed += status != 200
        ok += status == 200
        consecutive_failures = consecutive_failures if status == 200 else consecutive_failures + 1
    except OSError as exc:
        failed += 1
        consecutive_failures += 1
        if first_failure is None:
            first_failure = f"{type(exc).__name__}: {exc}"[:110]
    time.sleep(0.2)
stop.set()
elapsed = time.time() - t0
print(f"RESULT: {elapsed:.1f}s | /health ok={ok} failed={failed} | "
      f"load: normal={stats['normal']} rst={stats['rst']}", flush=True)
if failed:
    print(f"FIRST FAILURE after {elapsed:.1f}s: {first_failure}", flush=True)
print("VERDICT:", "API DEAD (stopped accepting)" if consecutive_failures >= 3 else "API ALIVE", flush=True)

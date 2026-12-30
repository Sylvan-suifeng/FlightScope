"""Local-only FS1 transport exercise. No flight hardware."""

import sys, time, select, socket, threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from data import demo
from link import HEADER, SAMPLE


class Board(threading.Thread):
    def __init__(self, port=14660):
        super().__init__(daemon=True)
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", port))
        self.port = self.server.getsockname()[1]
        self.server.listen(1)
        self.src = demo()
        topics = {}
        for k in self.src.series:
            t, _, f = k.partition(".")
            if t.startswith("vehicle_attitude") and f in ("roll", "pitch", "yaw"):
                continue
            topics.setdefault(t, []).append(f)
        lines = ["FS1"]
        self.map = {}
        for i, (t, fields) in enumerate(topics.items()):
            if "#" in t:
                continue
            lines.append(
                f"T {i} {3 if t + '#1' in topics else 1} {t} "
                + " ".join(f + ":float" for f in fields)
            )
            for j, f in enumerate(fields):
                self.map[i, 0, j] = t + "." + f
                if t + "#1" in topics:
                    self.map[i, 1, j] = t + "#1." + f
        self.catalog = ("\n".join(lines) + "\nEND\n").encode()
        self.stop = False
        self.wanted = {}

    def run(self):
        while not self.stop:
            if not select.select([self.server], [], [], 0.05)[0]:
                continue
            c, _ = self.server.accept()
            with c, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
                try:
                    self.serve(c, u)
                except (ConnectionError, OSError):
                    pass
        self.server.close()

    def serve(self, c, u):
        c.sendall(self.catalog)
        start = time.monotonic()
        seq = 0
        buf = b""
        items = []
        while not self.stop:
            if select.select([c], [], [], 0.003)[0]:
                b = c.recv(8192)
                if not b:
                    return
                buf += b
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    args = line.decode().split()
                    if args[0] == "PING":
                        c.sendall(b"PONG 0 0\n")
                    elif args[0] == "SUB":
                        epoch, port, n = map(int, args[1:4])
                        items = []
                        seq = 0
                        self.wanted = {}
                        # Fields in one observation share the same source timestamp.
                        snapshot_time = time.monotonic() - start
                        for field in args[4:]:
                            i, instance, f, hz = map(int, field.split(":"))
                            key = self.map[i, instance, f]
                            self.wanted[key] = hz
                            items.append([key, hz, snapshot_time])
                        assert n == len(items)
                        c.sendall(f"OK {epoch}\n".encode())
            now = time.monotonic() - start
            samples = []
            for j, item in enumerate(items):
                key, hz, at = item
                t, y = self.src.pair(key)
                while at <= now:
                    idx = max(0, t.searchsorted(at % 120, "right") - 1)
                    stamp = int((at + 1) * 1e6)
                    samples.append(
                        SAMPLE.pack(
                            j,
                            stamp,
                            float(y[idx]) if not key.endswith(".timestamp") else stamp,
                        )
                    )
                    at += 1.0 / hz
                item[2] = at
            for i in range(0, len(samples), 60):
                frame = HEADER.pack(b"FSD1", epoch, seq) + b"".join(samples[i : i + 60])
                if port:
                    u.sendto(frame, ("127.0.0.1", port))
                else:
                    c.sendall(f"DATA {len(frame)}\n".encode() + frame)
                seq += 1


if __name__ == "__main__":
    print("Local mock board: 127.0.0.1:14660  (Ctrl+C to stop)")
    Board().run()

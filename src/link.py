"""FlightScope FS1 transport. Never sends flight commands."""

from data import Source
import threading, queue, socket, struct, select, time, random, csv
import numpy as np
from collections import defaultdict

HEADER = struct.Struct("<4sII")
SAMPLE = struct.Struct("<HQd")


def connection_hint(error, host, port):
    if isinstance(error, ConnectionRefusedError):
        return f"{host}:{port} 拒绝连接，请在板端用 px4-flight_scope status 检查服务是否启动及端口是否匹配"
    if isinstance(error, TimeoutError):
        return f"{host}:{port} 超时，请检查网卡、板端服务与防火墙"
    if isinstance(error, ConnectionResetError) or str(error) == "目录不完整":
        return "板端提前断开，请检查允许的电脑 IPv4、客户端数量和端口"
    return str(error)


def parse_catalog(lines):
    if not lines or lines[0] != "FS1":
        raise ValueError("不是 FS1 数据源")
    s = Source("实时观测")
    s.live = True
    s.wire = {}
    for line in lines[1:]:
        _, tid, mask, topic, *fields = line.split()
        for i in range(10):
            if i and not int(mask) & (1 << i):
                continue
            t = topic + (f"#{i}" if i else "")
            if int(mask) & (1 << i):
                s.available.add(t)
            for j, entry in enumerate(fields):
                name, dtype = entry.split(":")
                k = t + "." + name
                s.catalog[k] = dtype
                s.wire[k] = f"{tid}:{i}:{j}"
    return s


class Recorder:
    def __init__(self):
        self.q = None
        self.error = ""
        self.thread = None

    def start(self, path):
        self.stop()
        self.error = ""
        q = queue.Queue(128)
        self.q = q

        def save():
            try:
                with open(path, "w", newline="", encoding="utf-8-sig") as f:
                    w = csv.writer(f)
                    w.writerow(("timestamp_us", "key", "value"))
                    while True:
                        rows = q.get()
                        if rows is None:
                            break
                        w.writerows(rows)
            except Exception as e:
                self.error = str(e)

        self.thread = threading.Thread(target=save, daemon=True)
        self.thread.start()

    def push(self, rows):
        if self.q is not None and rows:
            try:
                self.q.put_nowait(rows)
            except queue.Full:
                self.error = "磁盘写入不足，部分批次丢失"

    def stop(self):
        if self.q is not None:
            q, self.q = self.q, None
            if self.thread.is_alive():
                while self.thread.is_alive():
                    try:
                        q.put(None, timeout=0.2)
                        break
                    except queue.Full:
                        pass
                self.thread.join(3)


class Link(threading.Thread):
    def __init__(self, host, port, rec, local="", tcp=False, reconnect=True):
        self.local, self.tcp, self.reconnect = local, tcp, reconnect
        self.metrics = {}
        super().__init__(daemon=True)
        self.host, self.port, self.rec = host, port, rec
        self.stop_event = threading.Event()
        self.events = queue.Queue(120)
        self.want = {}
        self.control = queue.Queue(8)
        self.caps = {}
        self.applied = {}
        self.stats = "连接中"
        self.skip = 0

    def post(self, kind, value):
        try:
            self.events.put_nowait((kind, value))
        except queue.Full:
            self.skip += 1

    def close(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            try:
                with (
                    socket.create_connection(
                        (self.host, self.port),
                        timeout=3,
                        source_address=(self.local, 0),
                    ) as c,
                    socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u,
                ):
                    self.session(c, u)
            except Exception as ex:
                if self.stop_event.is_set():
                    break
                self.stats = connection_hint(ex, self.host, self.port) + (
                    " · 2 秒后重连" if self.reconnect else ""
                )
                self.post("down", self.stats)
                if not self.reconnect:
                    return
                self.stop_event.wait(2)

    def session(self, c, u):
        peer = c.getpeername()[0]
        u.bind((c.getsockname()[0], 0))
        u.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
        buf = b""
        while b"\nEND\n" not in buf:
            b = c.recv(65536)
            if not b or len(buf) > 4000000:
                raise ValueError("目录不完整")
            buf += b
            if buf.startswith(b"BUSY"):
                raise ValueError("客户端已满，稍后再试")
        raw, buf = buf.split(b"\nEND\n", 1)
        s = parse_catalog(raw.decode().splitlines())
        self.caps = {}
        self.applied = {}
        self.post("new", s)
        params = {}
        fetch = None
        requested = 0
        epoch = random.randint(1, 100000000)
        applied = None
        pending = {}
        keys = []
        seq = None
        got = lost = received = 0
        alive = last = batch = time.perf_counter()
        ping = sub = 0
        rows = []
        boarddrop = "0"
        rtt = 0.0
        version = 0
        ping_at = None
        while not self.stop_event.is_set():
            now = time.perf_counter()
            if now - alive > 5:
                raise TimeoutError("心跳超时")
            if now - ping > 1:
                c.sendall(b"PING\n")
                ping = now
                if ping_at is None:
                    ping_at = now
            if (
                self.caps
                and now - requested > 1.1
                and fetch is None
                and not self.control.empty()
            ):
                fetch = self.control.get_nowait()
                params = {}
                requested = now
                c.sendall(b"PARAMS\n")
            if fetch and now - requested > 12:
                raise TimeoutError("参数快照超时")
            want = {k: v for k, v in self.want.items() if k in s.wire}
            if applied != want and now - sub > 0.28:
                applied = want
                sub = now
                if (
                    len(want) > 128
                    or len({k.split(".")[0] for k in want}) > 32
                    or sum(want.values()) > 40000
                ):
                    self.post(
                        "warn",
                        "超出订阅上限，保留原订阅。最多 128 字段、32 话题实例、合计 40000 Hz",
                    )
                else:
                    epoch += 1
                    req = "".join(f" {s.wire[k]}:{v}" for k, v in want.items())
                    pending[epoch] = want
                    c.sendall(
                        f"SUB {epoch} {0 if self.tcp else u.getsockname()[1]} {len(want)}{req}\n".encode()
                    )
            ok, _, _ = select.select([c] if self.tcp else [c, u], [], [], 0.015)
            frames = []
            if c in ok:
                b = c.recv(8192)
                if len(buf) > 65536:
                    raise ValueError("控制帧超长")
                if not b:
                    raise ConnectionError("对端断开")
                buf += b
                while b"\n" in buf:
                    line, rest = buf.split(b"\n", 1)
                    if line.startswith(b"DATA "):
                        size = int(line[5:])
                        if not self.tcp or not 30 <= size <= 1200:
                            raise ValueError("无效数据帧")
                        if len(rest) < size:
                            break
                        frames.append(rest[:size])
                        buf = rest[size:]
                        continue
                    buf = rest
                    alive = now
                    if line.startswith(b"OK "):
                        version = int(line.split()[1])
                        self.applied = pending.pop(version, {})
                        keys = list(self.applied)
                        seq = None
                    elif line.startswith(b"ERR"):
                        self.post("warn", "飞控拒绝更改订阅，请检查频率和数量")
                        pending.clear()
                    elif line.startswith(b"PARAM ") and fetch:
                        _, name, value = line.decode().split()
                        if len(params) < 12000:
                            params[name] = value
                    elif line == b"PARAM_END" and fetch:
                        self.post("params", (fetch, params))
                        fetch = None
                    elif line == b"PARAM_BUSY" and fetch:
                        self.post("warn", "参数读取忙，请稍后补采")
                        fetch = None
                    elif line.startswith(b"PONG "):
                        parts = line.split()
                        if len(parts) == 13 and parts[2] == b"V21":
                            self.caps = dict(
                                zip(
                                    "clients scale free cpu fields hz rate bw policy".split(),
                                    map(int, parts[3:-1]),
                                )
                            )
                        if ping_at is not None:
                            rtt = (time.perf_counter() - ping_at) * 1000
                            ping_at = None
                        boarddrop = line.split()[-1].decode()
            if u in ok:
                b, addr = u.recvfrom(2048)
                if addr[0] == peer:
                    frames.append(b)
            for b in frames:
                if len(b) > 1200 or len(b) < 12 or (len(b) - 12) % 18:
                    continue
                magic, v, q = HEADER.unpack_from(b)
                if magic != b"FSD1" or not keys or v != version:
                    continue
                gap = 0 if seq is None else (q - seq - 1) & 0xFFFFFFFF
                if gap >= 0x80000000:
                    continue
                seq = q
                lost += gap
                got += 1
                received += len(b)
                for i, us, y in SAMPLE.iter_unpack(b[12:]):
                    if i < len(keys):
                        rows.append((us, keys[i], y))
            if now - batch >= 0.025:
                if rows:
                    self.rec.push(rows)
                    self.post("data", rows)
                    rows = []
                batch = now
            if now - last >= 1:
                self.metrics = dict(
                    kib_s=round(received / 1024 / (now - last), 2),
                    received=got,
                    gaps=lost,
                    rtt_ms=round(rtt, 2),
                    board_drops=int(boarddrop),
                    batch_drops=self.skip,
                )
                mode = "TCP" if self.tcp else "TCP+UDP"
                self.stats = f"{mode}  {c.getsockname()[0]}  RTT {rtt:.1f} ms   ·   {received / 1024 / (now - last):.1f} KiB/s   ·   序号缺口 {lost / max(1, got + lost):.2%}   ·   板端丢帧 {boarddrop}   ·   本地积压丢批 {self.skip}   ·   订阅 {len(keys)}"
                if self.caps:
                    self.stats += f"   ·   {self.caps['clients']} 台   分配 {self.caps['scale'] / 10:g}%   观测线程 {self.caps['cpu']}%"
                received = 0
                last = now


def append(s, rows, cache):
    by = defaultdict(list)
    if not s.origin:
        s.origin = min(r[0] for r in rows)
    for stamp, k, v in rows:
        by[k].append(((stamp - s.origin) * 1e-6, v))
    for k, a in by.items():
        t, y = np.asarray(a).T
        # Grow geometrically and compact only when the spare tail is exhausted.
        if not hasattr(s, "buffers"):
            s.buffers = {}
        buf, n = s.buffers.get(k, (None, 0))
        if n:
            take = t > buf[0, n - 1]
            t, y = t[take], y[take]
        if not len(t):
            continue
        if len(t) > 1 and not np.all(t[1:] > t[:-1]):
            take = np.r_[True, t[1:] > np.maximum.accumulate(t[:-1])]
            t, y = t[take], y[take]
        if buf is None or n + len(t) > buf.shape[1]:
            start = max(buf[0, :n].searchsorted(t[-1] - cache), n - 300000) if n else 0
            size = max(256, 2 * (n - start + len(t)))
            replacement = np.empty((2, size))
            if n > start:
                replacement[:, : n - start] = buf[:, start:n]
            n -= start
            buf = replacement
        buf[0, n : n + len(t)] = t
        buf[1, n : n + len(t)] = y
        n += len(t)
        s.buffers[k] = (buf, n)
        start = max(buf[0, :n].searchsorted(t[-1] - cache), n - 300000)
        s.add(k, buf[0, start:n], buf[1, start:n])

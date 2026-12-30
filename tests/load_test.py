"""Readonly telemetry load test. One OS process simulates N clients; does not simulate independent radios."""

import sys, time, csv, argparse, queue
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from link import Link, Recorder


def measure(host, port, fields, count, seconds, hz, mode, local, writer):
    clients = []
    for i in range(count):
        tcp = mode == "tcp" or (mode == "mixed" and i % 2 == 1)
        link = Link(host, port, Recorder(), local, tcp, False)
        link.want = dict.fromkeys(fields, hz)
        link.start()
        clients.append(
            (link, dict(status="connecting", samples=0, first=None, last=None))
        )
        time.sleep(0.08)
    started = time.perf_counter()
    try:
        while time.perf_counter() - started < seconds:
            for link, state in clients:
                for _ in range(32):
                    try:
                        kind, value = link.events.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "new":
                        missing = set(fields) - set(value.wire)
                        state["status"] = (
                            "missing " + str(sorted(missing)) if missing else "waiting"
                        )
                    elif kind in ["down", "warn"]:
                        state["status"] = str(value)
                    elif kind == "data":
                        if state["status"] == "waiting":
                            state["status"] = "receiving"
                        state["samples"] += len(value)
                        for us, key, _ in value:
                            if key == fields[0]:
                                state["first"] = state["first"] or us
                                state["last"] = us
            time.sleep(0.01)
    finally:
        for link, _ in clients:
            link.close()
        for link, _ in clients:
            link.join(3.2)
    ok = 0
    for i, (link, state) in enumerate(clients, 1):
        m = link.metrics
        if state["status"] == "receiving" and m.get("kib_s", 0) > 0:
            ok += 1
        writer.writerow(
            [
                count,
                i,
                "TCP" if link.tcp else "UDP",
                state["status"],
                state["samples"],
                round(state["samples"] / seconds, 2),
                *map(
                    m.get, "kib_s received gaps rtt_ms board_drops batch_drops".split()
                ),
            ]
        )
    print(
        f"{count} clients, {ok} receiving at final interval. Review CSV and board load before increasing."
    )
    return ok


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("host")
    a.add_argument("--port", type=int, default=14660)
    a.add_argument("--local", default="")
    a.add_argument("--clients", type=int, default=1, choices=range(1, 33))
    a.add_argument("--seconds", type=float, default=30)
    a.add_argument("--hz", type=int, default=100)
    a.add_argument("--mode", choices=["tcp", "udp", "mixed"], default="mixed")
    a.add_argument(
        "--fields",
        nargs="+",
        default=[f"vehicle_angular_velocity.xyz[{i}]" for i in range(3)],
    )
    a.add_argument(
        "--output", default="load_" + time.strftime("%Y%m%d_%H%M%S") + ".csv"
    )
    opt = a.parse_args()
    if opt.seconds < 3 or not 1 <= opt.hz <= 1000:
        a.error("seconds >=3 and Hz 1..1000")
    with open(opt.output, "x", encoding="utf-8-sig", newline="") as out:
        w = csv.writer(out)
        w.writerow(
            "clients id mode status samples samples_per_second kib_s_last frames gaps rtt_ms board_drops local_drops".split()
        )
        ok = measure(
            opt.host,
            opt.port,
            opt.fields,
            opt.clients,
            opt.seconds,
            opt.hz,
            opt.mode,
            opt.local,
            w,
        )
    sys.exit(0 if ok == opt.clients else 1)

"""Test sessions. GUI owns state. One ordered writer handles files and reports."""

import json, copy, time, csv, queue, os, math, threading, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime
import numpy as np
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
from panels import btn, row, vertical
from data import (
    load,
    Source,
    AGL_TARGET,
    CONVERSION_INPUT,
    CONVERSION_MODE,
    validity,
    flag_ok,
)
from report import workbook

ARM = "vehicle_status.arming_state"
MODE = "vehicle_status.nav_state"
FAIL = "vehicle_status.failsafe"
LAND = "vehicle_land_detected.landed"
GPS = "vehicle_gps_position."
FIX = GPS + "fix_type"
LAT = GPS + "latitude_deg"
LON = GPS + "longitude_deg"
RESET = "vehicle_local_position.z_reset_counter"
STATE = {
    ARM: "解锁",
    MODE: "模式",
    LAND: "着陆",
    FAIL: "失效保护",
    FIX: "GPS 定位",
    LAT: "纬度",
    LON: "经度",
    GPS + "satellites_used": "卫星数",
    RESET: "Z 重置次数",
    "vehicle_local_position.xy_reset_counter": "XY 重置次数",
    "battery_status.voltage_v": "电压 V",
    "battery_status.current_a": "电流 A",
    "battery_status.remaining": "剩余比例",
    "cpuload.load": "CPU 比例",
    "cpuload.ram_usage": "内存比例",
    "estimator_status.hgt_test_ratio": "EKF 高度检验比",
    "estimator_status.vel_test_ratio": "EKF 速度检验比",
    "vehicle_local_position.xy_valid": "水平位置有效",
    "vehicle_local_position.z_valid": "垂向位置有效",
}
STATE.update(
    {"vehicle_local_position." + k: k + " / NED" for k in "x y z vx vy vz".split()}
)
STATE.update({f"actuator_motors.control[{i}]": f"电机 {i + 1}" for i in range(4)})
INFO = "任务名称 机型 机号 起飞重量kg 测试人员 飞行人员 安全员 天气 风速 地点 纬度 经度 测试目的 结论 备注".split()


def atomic(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), "utf8")
    temp.replace(path)


def append_rows(path, head, rows):
    with path.open("a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if not f.tell():
            w.writerow(head)
        w.writerows(rows)


def memory():
    try:
        if sys.platform == "win32":
            import ctypes as ct

            buf = (ct.c_size_t * 16)()
            buf[0] = ct.sizeof(buf)
            if ct.windll.psapi.GetProcessMemoryInfo(
                ct.c_void_p(-1), ct.byref(buf), ct.sizeof(buf)
            ):
                return buf[2] / 1048576
        else:
            return (
                int(Path("/proc/self/statm").read_text().split()[1])
                * os.sysconf("SC_PAGE_SIZE")
                / 1048576
            )
    except Exception:
        pass
    return 0


def read_project(path):
    doc = json.loads((path / "task.json").read_text("utf8"))
    raw = path / "samples.csv"
    s = Source(path.name)
    if raw.exists() and raw.stat().st_size > 30:
        s = load(raw, review=False)
        offset = (s.origin - doc["origin"]) / 1e6
        for k, (t, y) in s.series.items():
            s.series[k] = (t + offset, y)
        s.end += offset
    s.origin = doc["origin"]
    s.end = max(s.end, doc["end"])
    return doc, s


class Tasks:
    def init_tasks(self):
        self.writer = ThreadPoolExecutor(1, thread_name_prefix="FlightScope")
        self.finished = queue.SimpleQueue()
        self.review_cache = {}
        self.root_tasks = self.root / "tests"
        self.root_tasks.mkdir(exist_ok=True)
        self.task_path = None
        self.recording = False
        self.last_save = 0
        self._skipped = 0
        self.doc = None
        self.backlog = 0
        self.tasks = self.menuBar().addMenu("测试")
        self.task_button = self.tasks.addAction("开始测试", self.start_task)
        self.end_button = self.tasks.addAction("结束测试", self.finish_task)
        self.end_button.setEnabled(False)
        self.auto_task = self.tasks.addAction("解锁自动开始、上锁结束")
        self.auto_task.setCheckable(True)
        self.auto_task.toggled.connect(self.subscribe)
        for name, fn in [
            ("测试资料", self.edit_info),
            ("记录事件", self.mark),
            ("事件列表与编辑", self.edit_events),
            ("补采参数", self.manual_params),
            ("参数变化", self.diff_params),
            ("报警规则", self.rules),
            ("保存项目截图", self.task_shot),
            ("打开 / 恢复项目", self.open_task),
            ("导出测试记录", self.export_task),
        ]:
            self.tasks.addAction(name, lambda checked=False, f=fn: f())
        self.filemenu.addAction("打开测试项目", lambda: self.open_task())
        self.filemenu.addAction("导出测试记录 XLSX", self.export_task)
        self.filemenu.addAction("导出事件 CSV", self.save_marks)
        G.QShortcut(G.QKeySequence("F8"), self, activated=self.mark)
        self.reset_events()

    def background(self, work, callback=None):
        def done(f):
            try:
                v = f.result()
            except Exception as ex:
                v = ex
            self.finished.put((callback, v))

        self.writer.submit(work).add_done_callback(done)

    def reset_events(self):
        self.review_path = None
        self.event_revision = 0
        self.previous = {}
        self.above = {}
        self.events = []
        self.doc = None
        self.task_path = None
        self.info = {}
        self.manual_location = False
        self.gps = None
        self.takeoff = False
        self.last_history = -10
        self.sortie = None
        self.auto_running = False
        self.raw_time = 0
        self.buffer = []
        self.storage = 0
        self.next_offline = 0

    def service(self, wall):
        while not self.finished.empty():
            fn, result = self.finished.get()
            try:
                if isinstance(result, Exception):
                    self.note("文件处理失败 · " + str(result))
                elif fn:
                    fn(result)
            except Exception as e:
                self.note(e)
        self.frames += 1
        if wall - self.frame_clock >= 1:
            now = time.process_time()
            self.perf = f"{self.frames / (wall - self.frame_clock):.0f} FPS   CPU {(now - self.proc) * 100 / (wall - self.frame_clock):.0f}%   {memory():.0f} MiB"
            self.proc = now
            self.frame_clock = wall
            self.frames = 0
        if not self.s.live and self.recording and self.now > self.next_offline:
            rows = []
            for k in dict.fromkeys([*self.requests, *STATE]):
                t, y = self.s.pair(k, self.next_offline, self.now)
                rows.extend(
                    (int(round(self.s.origin + x * 1e6)), k, float(v))
                    for x, v in zip(t, y)
                )
            self.next_offline = self.now + 0.0000001
            if rows:
                self.consume(sorted(rows))
        if self.recording:
            if self.link and self.link.skip > getattr(self, "_skipped", 0):
                self.add_event(
                    self.s.end, "接收队列丢批 " + str(self.link.skip), "异常"
                )
                self._skipped = self.link.skip
            if wall - self.storage > 0.3:
                self.flush_samples()
                self.storage = wall
            if wall - self.last_save >= 1:
                self.save_task()
                self.last_save = wall
        if (
            self.s.live
            and self.link
            and self.link.caps
            and self.doc
            and self.doc.pop("request_start", False)
        ):
            self.request_params("开始")

    def alarm(self, k):
        val, ok = W.QInputDialog.getText(
            self,
            "字段越界记录",
            k + "  下限,上限 · 清空取消",
            text=",".join(map(str, self.alarms.get(k, []))),
        )
        if not ok:
            return
        if not val.strip():
            self.alarms.pop(k, None)
        else:
            try:
                a, b = map(float, val.replace("，", ",").split(","))
                if not math.isfinite(a + b) or a >= b:
                    raise ValueError
                self.alarms[k] = [a, b]
            except ValueError:
                return self.note("请输入有效的下限和上限")
        self.above.pop(k, None)
        self.subscribe()

    def rules(self):
        if not self.alarms:
            return self.note("右击数据源字段设置越界报警")
        k, ok = W.QInputDialog.getItem(
            self, "报警规则", "选择可修改或取消", list(self.alarms), 0, False
        )
        if ok:
            self.alarm(k)

    def consume(self, rows):
        if not rows:
            return
        if self.recording:
            if not self.doc["origin"]:
                self.doc["origin"] = self.s.origin
            self.buffer.extend(rows)
        # Raw samples are stored unchanged. Evaluate alarms only when a
        # matching flag for this timestamp is available (including CSV playback).
        tracked = set(STATE) | set(self.alarms)
        if AGL_TARGET in self.alarms:
            virtual = []
            for us, key, val in rows:
                if key != CONVERSION_INPUT:
                    continue
                t = (us - self.s.origin) * 1e-6
                mode, mask = self.s.pair(CONVERSION_MODE, t - 1e-7, t + 1e-7)
                if len(mask) and mask[0] == 32:
                    virtual.append((us, AGL_TARGET, -val))
            rows = rows + virtual
        flags = {validity(k)[0] for k in self.alarms if validity(k)}
        markers = {(int(us), k): v for us, k, v in rows if k in flags}
        for stamp, k, value in sorted(
            (r for r in rows if r[1] in tracked and math.isfinite(r[2])),
            key=lambda r: r[0],
        ):
            t = (stamp - self.s.origin) * 1e-6
            test = validity(k)
            if test:
                flag, bit = test
                marker = markers.get((int(stamp), flag))
                if marker is not None:
                    if not flag_ok(marker, bit):
                        continue
                elif not self.s.sample_valid(k, t):
                    continue
            prev = self.previous.get(k)
            self.previous[k] = value
            if k in self.alarms:
                a, b = self.alarms[k]
                bad = not a <= value <= b
                if self.above.get(k, False) != bad:
                    msg = f"{k} = {value:.6g} " + ("越界" if bad else "恢复")
                    self.note(msg)
                    self.add_event(t, msg, "报警")
                self.above[k] = bad
            if value == prev:
                continue
            if k == ARM and value == 2:
                if self.auto_task.isChecked() and not self.recording and self.s.live:
                    self.start_task(auto=True, at=t)
                    self.buffer.extend(rows)
                if self.recording and self.sortie is None:
                    self.new_sortie(t)
                self.add_event(t, "解锁" if prev is not None else "接入时已解锁")
            elif k == ARM and prev == 2:
                self.add_event(t, "上锁")
                self.close_sortie(t)
                if self.auto_running:
                    self.finish_task(at=t)
            elif k == LAND:
                if value == 0:
                    self.takeoff = True
                    if self.sortie is not None:
                        self.sortie["takeoff"] = t
                elif self.sortie is not None and prev == 0:
                    self.sortie["land"] = t
                if prev is not None:
                    self.add_event(t, "降落" if value else "起飞")
            elif prev is not None and k in (
                MODE,
                FAIL,
                FIX,
                RESET,
                "vehicle_local_position.xy_reset_counter",
            ):
                self.add_event(
                    t,
                    f"{STATE[k]}  {prev:g} → {value:g}",
                    "异常"
                    if (
                        k == FAIL
                        and value
                        or k == FIX
                        and value < 3
                        or "reset_counter" in k
                    )
                    else "自动",
                )
        if self.recording:
            t = self.s.end if self.s.live else self.now
            if not self.takeoff and not self.manual_location:
                self.location(t)
            if t - self.last_history >= 0.5:
                self.last_history = t
                vals = [round(t, 4)] + [self.read(k, t) for k in STATE]
                path = self.task_path / "status.csv"
                self.background(lambda: append_rows(path, ["time_s", *STATE], [vals]))

    def read(self, k, t):
        v = self.s.value(k, t)
        return float(v) if np.isfinite(v) else ""

    def location(self, t):
        fix, lat, lon = [self.read(k, t) for k in [FIX, LAT, LON]]
        if (
            "" not in (fix, lat, lon)
            and 3 <= fix <= 6
            and abs(lat) <= 90
            and abs(lon) <= 180
        ):
            self.info.update(纬度=f"{lat:.7f}", 经度=f"{lon:.7f}")

    def add_event(self, t, msg, kind="自动"):
        item = dict(
            t=round(t, 6),
            name=msg,
            kind=kind,
            state=[
                self.read(k, t)
                for k in (
                    MODE,
                    ARM,
                    LAND,
                    "vehicle_local_position.z",
                    "battery_status.voltage_v",
                )
            ],
            key=kind in ("人工", "异常", "报警")
            or msg in ("解锁", "起飞", "降落", "上锁"),
        )
        self.event_revision += 1
        self.events.append(item)
        if self.marks and t<self.marks[-1][0]:
            self.rebuild_events()
        else:
            self.marks.append((t,msg))
            self.markers.addItem(f"{t:.2f} · {msg}")

    def mark(self):
        t = self.cursor_x if self.locked else self.now
        if self.s.live and self.online and self.running and not self.locked:
            t = self.s.end
        self.mark_at(t)

    def mark_at(self,t):
        self.add_event(t, "现场观察", "人工")
        self.note(f"{t:.3f} s  已记录，可在测试菜单补充说明")
        self.save_task()

    def attach_review(self):
        meta = getattr(self.s,"review",None)
        if not meta:
            return
        self.review_path = self.root / "reviews" / (meta["id"]+".json")
        self.events = copy.deepcopy(meta["events"])
        self.info = meta["info"].copy()
        if self.review_path in self.review_cache or self.review_path.exists():
            try:
                saved = self.review_cache.get(self.review_path) or json.loads(self.review_path.read_text("utf8"))
                self.events.extend(copy.deepcopy(saved["manual"]))
                self.info.update(saved["info"])
                for i,override in saved.get("overrides",{}).items():
                    idx = int(i)
                    if idx < len(meta["events"]) and meta["events"][idx]["t"] == override["t"]:
                        self.events[idx].update(name=override["name"],key=override["key"])
            except (ValueError,OSError,KeyError,TypeError) as e:
                self.review_path = None
                self.note("批注无法恢复，已保护原文件  "+str(e))
        self.rebuild_events()

    def save_review(self):
        path = self.review_path
        if not path:
            return
        original = self.s.review["events"]
        current = [e for e in self.events if e["kind"]!="人工"]
        data = copy.deepcopy(dict(info=self.info,
            manual=[e for e in self.events if e["kind"]=="人工"],
            overrides={str(i):e for i,e in enumerate(current)
                       if i<len(original) and e!=original[i]}))
        self.review_cache = {path:data}
        def write():
            path.parent.mkdir(exist_ok=True,parents=True)
            atomic(path,data)
        self.background(write)

    def review_document(self):
        meta = self.s.review
        return dict(start=0.,end=self.s.end,origin=self.s.origin,date=meta["date"],
                    source=self.s.label,complete=True,events=copy.deepcopy(self.events),
                    info=self.info.copy(),sorties=meta["sorties"],airborne=meta["airborne"],
                    land_known=meta["land_known"],
                    params={"日志初始":{k:str(v) for k,v in self.s.params.items()}})

    def jump_event(self,t):
        if self.s.live and t < self.start_time():
            return self.note("该事件已超出实时缓存，请打开测试项目回看")
        self.seek(t)
        self.locate(self.now,True)
        width = self.span_value()
        left = max(self.start_time(),min(t-width/2,self.s.end-width))
        for dock in self.charts:
            g = dock.widget()
            if g.linked:
                g.set_window(left,left+width)
        self.changed()

    def link_event(self, msg):
        if self.doc:
            self.add_event(self.s.end, msg, "异常")

    def rebuild_events(self):
        self.event_revision += 1
        self.changed()
        self.markers.clear()
        self.markers.addItem("事件标记")
        self.markers.view().setMinimumWidth(410)
        self.marks = []
        for i in sorted(self.events,key=lambda item:item["t"]):
            self.marks.append((i["t"], i["name"]))
            self.markers.addItem(f"{i['t']:.2f} · {i['name']}")

    def edit_events(self):
        d = W.QDialog(self)
        d.setWindowTitle("事件 · 单击时间回看，双击说明编辑")
        l = vertical(d)
        records = sorted(self.events,key=lambda e:e["t"])
        w = W.QTableWidget(len(records), 4)
        w.setHorizontalHeaderLabels(["时间 s", "类型", "说明", "首页"])
        for i, it in enumerate(records):
            for j, x in enumerate([it["t"], it["kind"], it["name"], ""]):
                cell = W.QTableWidgetItem(str(x))
                if j != 2:
                    cell.setFlags(cell.flags() & ~C.Qt.ItemIsEditable)
                if j == 3:
                    cell.setCheckState(C.Qt.Checked if it["key"] else C.Qt.Unchecked)
                w.setItem(i, j, cell)
        w.setColumnWidth(2, 395)
        w.setSelectionBehavior(W.QAbstractItemView.SelectRows)
        w.setSelectionMode(W.QAbstractItemView.SingleSelection)
        w.cellClicked.connect(
            lambda i, j: self.jump_event(records[i]["t"]) if j == 0 else None
        )
        l.addWidget(w)
        deleted = set()
        def delete():
            i = w.currentRow()
            if i >= 0 and records[i]["kind"] == "人工":
                deleted.add(i)
                w.hideRow(i)
            else:
                self.note("请选择人工事件，飞控原始事件保留")
        l.addLayout(row(btn("删除选中人工事件",delete),None,btn("取消",d.reject),btn("保存",d.accept)))
        d.resize(820, 520)
        if d.exec():
            for i in range(w.rowCount()):
                records[i].update(
                    name=w.item(i, 2).text(),
                    key=w.item(i, 3).checkState() == C.Qt.Checked,
                )
            ids = {id(records[i]) for i in deleted}
            self.events = [e for e in self.events if id(e) not in ids]
            self.rebuild_events()
            self.save_task()

    def edit_info(self):
        d = W.QDialog(self)
        d.setWindowTitle("测试资料 · 缺项可打印后手填")
        l = W.QFormLayout(d)
        inputs = {}
        for k in INFO:
            inputs[k] = W.QLineEdit(self.info.get(k, ""))
            l.addRow(k, inputs[k])
        l.addRow(btn("保存", d.accept))
        d.resize(470, 570)
        if d.exec():
            if any(inputs[k].isModified() for k in ["纬度", "经度"]):
                self.manual_location = True
            self.info.update(
                {
                    k: w.text()
                    for k, w in inputs.items()
                    if w.isModified() or k not in ("纬度", "经度")
                }
            )
            self.save_task()

    def new_sortie(self, t):
        self.sortie = dict(start=t)
        self.doc["sorties"].append(self.sortie)

    def close_sortie(self, t):
        if self.sortie is not None:
            self.sortie["end"] = t
        self.sortie = None

    def start_task(self, checked=False, auto=False, at=None):
        if self.recording:
            return
        t = at if at is not None else (self.s.end if self.s.live else self.now)
        dt = datetime.now()
        path = self.root_tasks / dt.strftime("%Y%m%d_%H%M%S_%f")
        try:
            path.mkdir()
        except OSError as e:
            return self.note(e)
        if self.review_path:
            self.save_review()
            self.review_path = None
            self.events = []
            self.rebuild_events()
        if self.doc:
            self.events = []
            self.rebuild_events()
            if not self.manual_location:
                self.info.pop("纬度", None)
                self.info.pop("经度", None)
        self._skipped = getattr(self.link, "skip", 0)
        self.recording = True
        self.auto_running = auto
        self.task_path = path
        self.last_history = -10
        self.next_offline = t
        self.takeoff = self.read(LAND, t) == 0
        self.doc = dict(
            start=t,
            end=t,
            date=dt.strftime("%Y-%m-%d %H:%M:%S"),
            origin=self.s.origin,
            source=self.s.label,
            sorties=[],
            params={},
            complete=False,
            request_start=bool(self.s.live),
            layout=self.snapshot(),
        )
        if not self.manual_location and not self.takeoff:
            self.location(t)
        if self.read(ARM, t) == 2:
            self.new_sortie(t)
        self.add_event(t, "测试开始")
        if not self.s.live or (self.link and self.link.caps):
            self.request_params("开始")
            self.doc.pop("request_start", None)
        self.task_button.setEnabled(False)
        self.end_button.setEnabled(True)
        self.tasks.setTitle("测试 ●")
        self.subscribe()
        self.save_task()
        self.note("测试已开始  " + str(path))

    def flush_samples(self):
        rows, self.buffer = self.buffer, []
        if not rows:
            return
        if self.backlog > 1000000:
            self.add_event(self.s.end, "磁盘积压，原始样本缺失", "异常")
            return
        self.backlog += len(rows)
        path = self.task_path / "samples.csv"

        def write():
            try:
                append_rows(path, ["timestamp_us", "key", "value"], rows)
            finally:
                self.backlog -= len(rows)

        self.background(write)

    def finish_task(self, checked=False, at=None):
        if not self.recording:
            return
        t = at if at is not None else (self.s.end if self.s.live else self.now)
        self.flush_samples()
        self.close_sortie(t)
        self.add_event(t, "测试结束")
        self.doc.update(
            complete=True, end=t, origin=self.s.origin, layout=self.snapshot()
        )
        self.doc.pop("request_start", None)
        self.request_params("结束")
        self.recording = self.auto_running = False
        self.task_button.setEnabled(True)
        self.end_button.setEnabled(False)
        self.tasks.setTitle("测试")
        self.save_task()
        self.subscribe()
        self.note("已结束 · " + str(self.task_path))

    def save_task(self):
        if not self.doc:
            return self.save_review()
        if self.recording:
            self.doc.update(
                origin=self.s.origin,
                end=self.s.end if self.s.live else self.now,
                layout=self.snapshot(),
            )
        self.doc.update(
            events=self.events, info=self.info, manual_location=self.manual_location
        )
        path = self.task_path / "task.json"
        data = copy.deepcopy(self.doc)
        self.background(lambda: atomic(path, data))

    def request_params(self, stage):
        if self.s.live:
            if self.link and self.link.caps and not self.link.control.full():
                self.link.control.put_nowait((str(self.task_path), stage))
            else:
                self.note("未能读取参数，需连接 V2.1 观测服务")
        elif self.s.params and self.doc:
            self.doc["params"][stage] = {k: str(v) for k, v in self.s.params.items()}

    def manual_params(self):
        self.request_params("补采 " + time.strftime("%H%M%S"))
        self.save_task()

    def receive_params(self, tag, data):
        path, stage = tag
        if path == str(self.task_path):
            self.s.params = data
            if self.doc:
                self.doc["params"][stage] = data
                self.save_task()
            self.note(f"{stage}  获取 {len(data)} 个参数")
        elif path != "None" and Path(path).parent == self.root_tasks:

            def update():
                f = Path(path) / "task.json"
                d = json.loads(f.read_text("utf8"))
                d["params"][stage] = data
                atomic(f, d)

            self.background(update)

    def diff_params(self):
        if not self.doc or len(self.doc["params"]) < 2:
            return self.note("需要至少两次快照")
        values = list(self.doc["params"].values())
        a, b = values[0], values[-1]
        self.table(
            "首次与末次参数差异",
            ["参数", "首次", "末次"],
            [
                (k, a.get(k, ""), b.get(k, ""))
                for k in sorted(a.keys() | b.keys())
                if a.get(k) != b.get(k)
            ],
        )

    def task_shot(self):
        if not self.doc:
            return self.shot()
        p = self.task_path / datetime.now().strftime("view_%H%M%S_%f.png")
        image = self.grab().toImage()
        self.background(
            lambda: image.save(str(p)),
            lambda ok: self.note(str(p) if ok else "截图失败"),
        )

    def open_task(self, path=None):
        if self.recording:
            return self.note("请先结束测试")
        if not path:
            path = W.QFileDialog.getExistingDirectory(
                self, "选择含 task.json 的目录", str(self.root_tasks)
            )
        if not path:
            return
        path = Path(path)

        def show(result):
            doc, s = result
            self.disconnect()
            self.pending_layout = doc["layout"]
            self.use(s)
            self.doc = doc
            self.task_path = path
            self.events = doc["events"]
            self.info = doc["info"]
            self.manual_location = doc.get("manual_location", False)
            self.rebuild_events()
            self.seek(doc["start"])
            if not doc["complete"]:
                self.note("已恢复中断的测试 · 数据截至最后一次写入")

        self.background(lambda: read_project(path), show)

    def export_task(self):
        offline = not self.doc and hasattr(self.s,"review")
        if not self.doc and not offline:
            return self.note("请导入日志、开始测试或打开项目")
        if (
            self.s.live
            and self.link
            and self.link.caps
            and not self.recording
            and "结束" not in self.doc["params"]
        ):
            self.note("结束参数未返回，可等待或补采后再导出")
        doc = self.review_document() if offline else self.doc
        options = ["整个日志" if offline else "整个任务"]
        a,b = self.interval()
        options.append(f"当前选区  {a:.3f} – {b:.3f} s")
        if doc["sorties"]:
            options.append("每个架次独立文件")
        scope,ok = W.QInputDialog.getItem(self,"导出范围","测试记录及事件明细",options,0,False)
        if not ok:
            return
        per = scope.startswith("每")
        selection = (a,b) if scope.startswith("当前") else None
        p = W.QFileDialog.getSaveFileName(
            self,
            "保存测试记录",
            str(Path.home() / (Path(self.s.label).stem+"-测试记录.xlsx") if offline else self.task_path / "测试记录.xlsx"),
            "Excel (*.xlsx)",
        )[0]
        if not p:
            return
        self.flush_samples()
        self.save_task()
        if not p.lower().endswith(".xlsx"):
            p += ".xlsx"
        doc = copy.deepcopy(doc)
        path = self.task_path
        source = None
        if offline:
            source = copy.copy(self.s)
            source.series = self.s.series.copy()
            source.catalog = self.s.catalog.copy()

        def export():
            for i, sortie in enumerate(doc["sorties"] if per else [None]):
                dst = Path(p)
                if per:
                    dst = dst.with_name(dst.stem + f"_{i + 1:02d}.xlsx")
                workbook(doc, path, dst, sortie, source, selection)
            return "已导出 · " + (str(Path(p).parent) if per else p)

        self.background(export, self.note)

"""Desktop workspace, demand aggregation and template persistence."""

import copy, json, time, os, queue, threading
from pathlib import Path
import numpy as np
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from data import (
    ATT,
    POS,
    MOT,
    validity,
    rate,
    load,
    AGL_TARGET,
    CONVERSION_INPUT,
    CONVERSION_MODE,
)
from panels import factor_for, specs, btn, row, vertical
from tasks import Tasks, atomic, STATE, ARM


class Workspace(Tasks):
    def prepare(self, root):
        self.root = root
        self.focus_plot = None
        self.cursor_x = None
        self.locked = self.syncing = False
        self.picks = {}
        self.perf = ""
        self.rate_default = 100
        self.status_keys = list(STATE)
        self.alarms = {}
        self.requests = {}
        self.frame_clock = time.monotonic()
        self.proc = time.process_time()
        self.frames = 0
        self.pending_layout = None
        self.saved = {}
        self.path = root / "layouts.json"
        self.setAcceptDrops(True)
        self.viewmenu.addAction("增加图表", self.new_chart)
        self.viewmenu.addAction(
            "删除选中图表",
            lambda: self.remove_chart(self.focus_plot.parentWidget())
            if self.focus_plot
            else None,
        )
        self.tpl.addAction("重命名模板", lambda: self.change_template(False))
        self.tpl.addAction("删除模板", lambda: self.change_template(True))
        self.tpl.addAction("导出当前布局 JSON", self.export_template)
        if self.path.exists():
            try:
                opt = json.loads(self.path.read_text("utf8"))
                for name, obj in opt["saved"].items():
                    self.register(name, obj)
                self.pending_layout = opt.get("last")
                self.templates.setCurrentText(opt.get("name", "角速度环"))
            except Exception as ex:
                self.note(ex)
        self.tools.addAction("订阅详情与带宽", self.pressure)
        self.tools.addAction("当前图表频率", self.plot_rate)
        self.tools.addAction("全局默认频率", self.global_rate)
        self.coupled = self.tools.addAction("默认订阅 Hz 跟随显示 FPS")
        self.coupled.setCheckable(True)
        self.coupled.toggled.connect(self.subscribe)
        self.stop_hidden = self.tools.addAction("隐藏曲线时停止订阅")
        self.stop_hidden.setCheckable(True)
        self.stop_hidden.toggled.connect(self.subscribe)
        self.show_events = self.tools.addAction("图上显示事件标记")
        self.show_events.setCheckable(True)
        self.show_events.setChecked(True)
        self.show_events.toggled.connect(self.changed)
        self.pause_cursor = self.tools.addAction("单击锁定时暂停显示")
        self.pause_cursor.setCheckable(True)
        self.pause_cursor.setChecked(True)
        self.tools.addAction("选区阶跃分析", self.steps)
        self.tools.addAction("叠加另一份 CSV / ULog", self.overlay)
        self.tools.addAction("清除叠加", self.clear_overlay)
        G.QShortcut(G.QKeySequence("Escape"), self, activated=self.release)
        self.fftDock.visibilityChanged.connect(self.subscribe)
        self.fft.type.currentIndexChanged.connect(self.subscribe)
        self.status_table = W.QTableWidget(0, 2)
        self.status_table.setHorizontalHeaderLabels(["字段", "值"])
        self.status_table.horizontalHeader().setStretchLastSection(True)
        self.status_table.verticalHeader().hide()
        self.status_table.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        box = W.QWidget()
        layout = vertical(box)
        layout.addWidget(self.status_table)
        layout.addWidget(btn("选择及排列字段", self.status_config))
        self.status_dock = self.dock(
            "飞行状态", box, C.Qt.LeftDockWidgetArea, self.treeDock
        )
        self.status_dock.hide()
        self.status_dock.visibilityChanged.connect(self.subscribe)
        self.init_tasks()
        self.overlay_source = None

    def activate(self, g, force=False):
        if not force and g is self.focus_plot:
            return
        self.focus_plot = g
        for d in self.charts:
            d.setStyleSheet(
                "QDockWidget::title {background:#12695f;color:white;padding:6px;}"
                if d.widget() is g
                else ""
            )
        self.syncing = True
        self.select(g.keys() if g else [])
        self.syncing = False

    def eventFilter(self, obj, e):
        if e.type() == C.QEvent.MouseButtonPress and obj in self.charts:
            self.activate(obj.widget())
        if e.type() == C.QEvent.Close and obj in self.charts:
            C.QTimer.singleShot(
                0, lambda: self.remove_chart(obj) if obj in self.charts else None
            )
        return False

    def locate(self, x, lock=False):
        if lock:
            if self.pause_cursor.isChecked():
                self.set_play(False)
                self.now = float(np.clip(x,self.start_time(),self.s.end))
                x = self.now
                for dock in self.charts:
                    if dock.widget().linked:
                        dock.widget().follow = False
            self.locked = True
        self.cursor_x = x
        for d in self.charts:
            g = d.widget()
            if not d.isHidden() and g.linked:
                g.cursor.setValue(x)
                g.readout(x)
        if lock:
            self.changed()

    def release(self):
        self.locked = False
        self.cursor_x = None
        self.fft.reset_probe()
        self.changed()

    def start_time(self):
        return max(0, self.s.end - self.cache) if self.s.live else 0

    def resume(self):
        self.release()
        self.region_value = None
        if self.s.live:
            self.now = self.s.end
        elif self.now >= self.s.end:
            self.now = 0
        for d in self.charts:
            if d.widget().linked:
                d.widget().follow = True
                d.widget().show_range(None)
        self.set_play(True)

    def fps_change(self, fps):
        if hasattr(self, "timer"):
            self.timer.setInterval(round(1000 / fps))
        self.subscribe()

    def rate_prompt(self, keys, title):
        n, ok = W.QInputDialog.getInt(
            self, title, "Hz · 0 取消字段覆盖", self.hz.value(), 0, 1000
        )
        if ok:
            for k in keys:
                if n:
                    self.set_rate(k, n)
                else:
                    self.rates.pop(k, None)
                    it = self.nodes[k]
                    it.setText(0, it.text(0).split("  @")[0])
                    it.setToolTip(1, "")
            self.subscribe()

    def plot_rate(self):
        if not self.focus_plot:
            return
        d = self.focus_plot.spec
        n, ok = W.QInputDialog.getInt(
            self,
            "图表频率",
            "Hz · 0 使用默认频率，单字段设置优先",
            d.get("hz", 0),
            0,
            1000,
        )
        if ok:
            d["hz"] = n
            self.subscribe()

    def global_rate(self):
        n, ok = W.QInputDialog.getInt(
            self,
            "默认订阅频率",
            "Hz · 字段、图表可单独覆盖",
            self.rate_default,
            1,
            1000,
        )
        if ok:
            self.rate_default = n
            self.coupled.setChecked(False)
            self.subscribe()

    def subscribe(self, *_):
        if not hasattr(self, "recording") or getattr(self, "restoring", False):
            return
        want = {}
        why = {}
        base = (
            int(self.fps.currentText())
            if self.coupled.isChecked()
            else self.rate_default
        )

        def ask(key, hz, reason):
            if key == AGL_TARGET:
                for source in (CONVERSION_INPUT, CONVERSION_MODE):
                    ask(source, hz, reason)
                return
            if key in self.s.formulas:
                for k in self.s.formulas[key][1]:
                    if not k.startswith("math."):
                        ask(k, hz, "计算 " + key)
                return
            t, _, f = key.partition(".")
            if t in (ATT, ATT + "_setpoint") and f in ("roll", "pitch", "yaw"):
                for i in range(4):
                    ask(f"{t}.{'q' if t == ATT else 'q_d'}[{i}]", hz, reason)
                return
            if key not in getattr(self.s, "wire", self.s.catalog):
                return
            want[key] = max(hz, want.get(key, 0))
            why.setdefault(key, set()).add(reason)

        for d in self.charts:
            if not d.isHidden() and getattr(d, "exposed", True):
                spec = d.widget().spec
                for c in spec["curves"]:
                    if c["show"] or not self.stop_hidden.isChecked():
                        ask(
                            c["key"],
                            self.rates.get(c["key"], spec.get("hz") or base),
                            spec["title"],
                        )
        if not self.fftDock.isHidden() and getattr(self.fftDock, "exposed", True):
            for k in self.fft.keys():
                if self.stop_hidden.isChecked() and self.fft.type.currentIndex()<2 and not self.fft.styles.get(k,{}).get("show",True):
                    continue
                ask(k, self.rates.get(k, base), "频谱")
        if not self.flightDock.isHidden() and getattr(self.flightDock, "exposed", True):
            for t, fields in [
                (ATT, "roll"),
                (ATT + "_setpoint", "roll"),
                (
                    POS,
                    "x y z vx vy vz ax ay az xy_valid z_valid xy_reset_counter z_reset_counter",
                ),
                (POS + "_setpoint", "x y z"),
                (MOT, "control[0] control[1] control[2] control[3]"),
                ("battery_status", "remaining"),
                ("vehicle_thrust_setpoint", "xyz[0] xyz[1] xyz[2]"),
            ]:
                for f in fields.split():
                    ask(t + "." + f, 2 if f == "remaining" else 25, "三维")
        if not self.status_dock.isHidden() and getattr(
            self.status_dock, "exposed", True
        ):
            for k in self.status_keys:
                ask(k, self.rates.get(k, 5), "状态")
        if self.auto_task.isChecked():
            ask(ARM, 5, "自动记录")
        if self.recording:
            for k in STATE:
                ask(k, 5, "测试")
        for k in self.alarms:
            ask(k, self.rates.get(k, 10), "报警")
        checks = {}
        for k in list(want):
            flag = validity(k)
            if flag:
                checks.setdefault(flag[0], []).append(k)
        for flag, keys in checks.items():
            peak = max([want.get(flag, 0)] + [want[k] for k in keys])
            for k in keys + [flag]:
                ask(k, peak, "状态同步")
        self.requests = want
        self.why = why
        if self.link and self.s.live:
            self.link.want = want

    def pressure(self):
        self.subscribe()
        c = getattr(self.link, "caps", {})
        a = getattr(self.link, "applied", {})
        n = sum(self.requests.values())
        title = f"订阅 {len(self.requests)} / {c.get('fields', 128)}  ·  请求 {n} 样本/s  ·  净载荷 {n * 18 / 1000:.2f} kB/s"
        if c:
            title += f"  ·  全局余量 {c['free']} 样本/s  ·  本机上限 {c['hz']} 样本/s，{c['bw']} kB/s  ·  分配 {c['scale'] / 10:g}%"
        self.table(
            title,
            ["字段", "请求 Hz", "已确认 Hz（限流前）", "实测 Hz", "来源"],
            [
                [
                    k,
                    self.requests.get(k, "—"),
                    a.get(k, "—"),
                    round(rate(self.s.pair(k)[0]), 2),
                    "、".join(sorted(self.why.get(k, ()))),
                ]
                for k in sorted(set(a) | set(self.requests))
            ],
        )

    def snapshot(self):
        for i, d in enumerate(self.charts):
            d.setObjectName("plot" + str(i))
        f = self.fft
        v = self.flight
        return copy.deepcopy(
            dict(
                plots=[d.widget().settings() for d in self.charts],
                stop_hidden=self.stop_hidden.isChecked(),
                show_events=self.show_events.isChecked(),
                fft_styles=f.styles,
                fft_excluded=sorted(f.excluded),
                rates=self.rates,
                math=self.s.formulas,
                default=self.rate_default,
                coupled=self.coupled.isChecked(),
                pause=self.pause_cursor.isChecked(),
                fps=self.fps.currentText(),
                span=self.span.currentText(),
                fields=self.status_keys,
                alarms=self.alarms,
                fft=[
                    f.type.currentIndex(),
                    f.n.currentIndex(),
                    f.win.currentIndex(),
                    f.low.value(),
                    f.high.value(),
                    f.log.isChecked(),
                ],
                viewpoint=[v.scene.az, v.scene.el, v.scene.zoom, *v.scene.pan.tolist()],
                camera=[
                    v.scene.camera,
                    v.ghost.isChecked(),
                    v.arrows.isChecked(),
                    v.scale.value(),
                    not v.xy.isHidden(),
                ],
                state=bytes(self.saveState().toBase64()).decode(),
                geometry=bytes(self.saveGeometry().toBase64()).decode(),
                active=next(
                    (
                        i
                        for i, d in enumerate(self.charts)
                        if d.widget() is self.focus_plot
                    ),
                    0,
                ),
            )
        )

    def apply_template(self, name):
        self.templates.setCurrentText(name)
        self.restore(self.saved.get(name, dict(plots=self.forms[name])))

    def restore(self, obj):
        self.release()
        self.region_value = None
        self.fft.excluded.clear()
        self.fft.styles.clear()
        self.restoring = True
        custom = "state" in obj
        self.focus_plot = None
        old = self.charts
        self.charts = []
        for d in old:
            self.removeDockWidget(d)
            d.setParent(None)
            d.deleteLater()
        if "rates" in obj:
            self.rates = obj["rates"].copy()
            self.s.formulas = copy.deepcopy(obj.get("math", {}))
            for k, (e, ks) in self.s.formulas.items():
                self.s.catalog[k] = "derived"
                try:
                    self.s.compute(k, e, ks)
                except ValueError:
                    pass
            self.tree_build()
        missing = []
        for i, spec in enumerate(copy.deepcopy(obj["plots"])):
            missing.extend(
                c["key"] for c in spec["curves"] if c["key"] not in self.nodes
            )
            d = self.chart(spec)
            d.setObjectName("plot" + str(i))
            d.show()
        if custom:
            f = self.fft
            v = self.flight
            a, b, c, lo, hi, log = obj["fft"]
            self.stop_hidden.setChecked(obj.get("stop_hidden",False))
            self.show_events.setChecked(obj.get("show_events",True))
            f.styles = copy.deepcopy(obj.get("fft_styles",{}))
            f.excluded = set(obj.get("fft_excluded",[]))
            f.reset_probe()
            f.type.setCurrentIndex(a)
            f.n.setCurrentIndex(b)
            f.win.setCurrentIndex(c)
            f.low.setValue(lo)
            f.high.setValue(hi)
            f.log.setChecked(log)
            cam, ghost, arr, scale, xy = obj["camera"]
            v.camera_buttons[cam].click()
            if "viewpoint" in obj:
                v.scene.az, v.scene.el, v.scene.zoom, *pan = obj["viewpoint"]
                v.scene.pan[:] = pan
            v.ghost.setChecked(ghost)
            v.arrows.setChecked(arr)
            v.scale.setValue(scale)
            v.xy.setVisible(xy)
            self.status_keys = list(obj["fields"])
            self.alarms = obj["alarms"].copy()
            self.rate_default = obj["default"]
            self.coupled.setChecked(obj["coupled"])
            self.pause_cursor.setChecked(obj["pause"])
            self.fps.setCurrentText(obj["fps"])
            self.span.setCurrentText(obj["span"])
            self.restoreGeometry(C.QByteArray.fromBase64(obj["geometry"].encode()))
            self.restoreState(C.QByteArray.fromBase64(obj["state"].encode()))
        else:
            self.layout_reset()
            self.fftDock.setVisible(self.templates.currentText() == "机械振动")
        self.restoring = False
        self.theme()
        self.activate(
            self.charts[min(obj.get("active", 0), len(self.charts) - 1)].widget()
            if self.charts
            else None,
            True,
        )
        self.subscribe()
        if missing:
            self.note("当前数据源缺少  " + "、".join(missing))

    def persist(self):
        atomic(
            self.path,
            dict(
                saved=self.saved,
                last=self.snapshot(),
                name=self.templates.currentText(),
            ),
        )

    def register(self, name, obj):
        if name in self.forms and name not in self.saved:
            name += " · 自定义"
        if len(obj["plots"]) > 40:
            raise ValueError("模板图表过多")
        for spec in obj["plots"]:
            if not isinstance(spec["title"], str) or len(spec["curves"]) > 128:
                raise ValueError("模板图表无效")
            for c in spec["curves"]:
                if (
                    not all(
                        isinstance(c.get(k), str)
                        for k in ("key", "color", "alias", "unit")
                    )
                    or not G.QColor(c["color"]).isValid()
                ):
                    raise ValueError("曲线定义无效")
                c.setdefault("show", True)
                c["width"] = min(8.,max(.5,float(c.get("width",1))))
            for axis in ("xrange","yrange"):
                if spec.get(axis) is not None:
                    a,b = map(float,spec[axis])
                    if not np.isfinite([a,b]).all() or a>=b:
                        raise ValueError("无效坐标范围")
                    spec[axis] = [a,b]
            spec["hz"] = min(1000, max(0, int(spec.get("hz", 0))))
        for key,style in obj.get("fft_styles",{}).items():
            if style.get("key")!=key or not isinstance(style.get("alias"),str) or not G.QColor(style.get("color","")).isValid():
                raise ValueError("频谱样式无效")
            style["show"] = bool(style.get("show",True))
            style["width"] = min(8.,max(.5,float(style.get("width",1.6))))
        obj["rates"] = {
            k: min(1000, max(1, int(v))) for k, v in obj.get("rates", {}).items()
        }
        self.saved[name] = obj
        self.forms[name] = obj["plots"]
        if self.templates.findText(name) < 0:
            self.templates.addItem(name)
        return name

    def save_template(self):
        name, ok = W.QInputDialog.getText(
            self, "保存模板", "模板名称（同名更新）", text=self.templates.currentText()
        )
        if ok and name.strip():
            self.templates.setCurrentText(self.register(name.strip(), self.snapshot()))
            self.persist()

    def change_template(self, delete):
        name = self.templates.currentText()
        if name not in self.saved:
            return self.note("内置模板请先另存为自定义模板")
        if delete:
            if W.QMessageBox.question(self, "删除模板", name) != W.QMessageBox.Yes:
                return
        else:
            n, ok = W.QInputDialog.getText(self, "重命名", "新名称", text=name)
            if not ok or not n.strip() or n.strip() in self.forms:
                return
            self.templates.setCurrentText(self.register(n.strip(), self.saved[name]))
        self.templates.removeItem(self.templates.findText(name))
        del self.forms[name], self.saved[name]
        self.persist()

    def export_template(self):
        p = W.QFileDialog.getSaveFileName(self, "模板", "布局.json", "JSON (*.json)")[0]
        if p:
            atomic(Path(p), self.snapshot())

    def import_template(self, path=None):
        if not path:
            path = W.QFileDialog.getOpenFileName(self, "模板", "", "JSON (*.json)")[0]
        if path:
            old = self.snapshot()
            try:
                obj = json.loads(Path(path).read_text("utf8"))
                self.apply_template(self.register(Path(path).stem, obj))
                self.persist()
            except Exception as ex:
                self.restore(old)
                self.note(ex)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            path = Path(e.mimeData().urls()[0].toLocalFile())
            if path.is_dir() or path.name == "task.json":
                self.open_task(path if path.is_dir() else path.parent)
            elif path.suffix.lower() == ".json":
                self.import_template(path)
            e.acceptProposedAction()

    def toggle_status(self):
        self.status_dock.setVisible(self.status_dock.isHidden())

    def status_config(self):
        d = W.QDialog(self)
        d.setWindowTitle("状态字段 · 拖动排序，勾选显示")
        l = vertical(d)
        w = W.QListWidget()
        w.setDragDropMode(W.QAbstractItemView.InternalMove)
        for k in dict.fromkeys(self.status_keys + list(STATE) + list(self.picks)):
            i = W.QListWidgetItem(k, w)
            i.setCheckState(C.Qt.Checked if k in self.status_keys else C.Qt.Unchecked)
        l.addWidget(w)
        l.addWidget(btn("应用", d.accept))
        d.resize(450, 500)
        if d.exec():
            self.status_keys = [
                w.item(i).text()
                for i in range(w.count())
                if w.item(i).checkState() == C.Qt.Checked
            ]
            self.subscribe()
            self.changed()

    def refresh_status(self):
        if self.status_dock.isHidden():
            return
        w = self.status_table
        w.setRowCount(len(self.status_keys))
        for i, k in enumerate(self.status_keys):
            v = self.s.value(k, self.cursor_x if self.locked else self.now)
            txt = f"{v:.6g}" if np.isfinite(v) else "—"
            if k == ARM and np.isfinite(v):
                txt = "已解锁" if v == 2 else "未解锁"
            if k == "vehicle_status.nav_state" and np.isfinite(v):
                txt = {
                    0: "手动",
                    1: "定高",
                    2: "定点",
                    3: "任务",
                    4: "盘旋",
                    5: "返航",
                    14: "板外",
                    17: "起飞",
                    18: "降落",
                }.get(v, txt)
            for j, x in enumerate([STATE.get(k, k), txt]):
                if not w.item(i, j):
                    w.setItem(i, j, W.QTableWidgetItem())
                w.item(i, j).setText(x)
                w.item(i, j).setToolTip(k)

    def steps(self):
        rows = []
        for k in self.selected():
            t, y = self.s.observed(k, *self.interval())
            ok = np.isfinite(y)
            t, y = t[ok], y[ok]
            if len(y) < 10:
                continue
            n = max(1, len(y) // 10)
            a, b = np.mean(y[:n]), np.mean(y[-n:])
            if abs(b - a) < 1e-9:
                continue
            u = (y - a) / (b - a)
            i = np.flatnonzero(u >= 0.1)
            j = np.flatnonzero(u >= 0.9)
            if len(i) and len(j):
                rows.append(
                    [
                        k,
                        round(t[j[0]] - t[i[0]], 5),
                        round(max(0, u.max() - 1) * 100, 3),
                        a,
                        b,
                    ]
                )
        self.table(
            "单阶跃估算 · 选区首尾各 10% 作为稳态",
            ["字段", "10–90% s", "超调 %", "初值", "终值"],
            rows,
        )

    def overlay(self):
        path = W.QFileDialog.getOpenFileName(
            self, "叠加同字段 · 按起点对齐", "", "数据 (*.csv *.ulg)"
        )[0]
        if path:
            self.background(lambda: load(path,review=False), self.show_overlay)

    def clear_overlay(self):
        self.overlay_source = None
        for d in self.charts:
            g = d.widget()
            for l in getattr(g, "overlay", []):
                g.p.removeItem(l)
            g.overlay = []

    def show_overlay(self, s):
        self.clear_overlay()
        self.overlay_source = s
        for d in self.charts:
            d.widget().add_overlay(s)

    def shutdown(self):
        if self.recording:
            self.finish_task()
        try:
            self.persist()
        except OSError as e:
            self.note(e)
        self.writer.shutdown(wait=True)

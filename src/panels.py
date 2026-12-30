import numpy as np
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
import pyqtgraph as pg
from scipy.signal import find_peaks
from data import describe, rate, spectrum, POS, ATT, SP, MOT, TOR, RATE
from scene import Scene, tracks

COLORS = [
    "#28ddc4",
    "#ffb760",
    "#7baaff",
    "#ee80b9",
    "#b693ff",
    "#c0dc60",
    "#fb7676",
    "#58b6dc",
]


def btn(text, fn, tip=""):
    b = W.QPushButton(text)
    b.setSizePolicy(W.QSizePolicy.Maximum, W.QSizePolicy.Fixed)
    b.clicked.connect(lambda: fn())
    b.setToolTip(tip)
    b.setCursor(C.Qt.PointingHandCursor)
    return b


def combo(values, index=0):
    w = W.QComboBox()
    w.addItems(list(map(str, values)))
    w.setCurrentIndex(index)
    return w


def row(*items):
    l = W.QHBoxLayout()
    l.setContentsMargins(0, 0, 0, 0)
    l.setSpacing(5)
    for item in items:
        if item is None:
            l.addStretch()
        elif isinstance(item, str):
            l.addWidget(W.QLabel(item))
        else:
            l.addWidget(item)
    return l


def vertical(w):
    a = W.QVBoxLayout(w)
    a.setContentsMargins(7, 6, 7, 6)
    a.setSpacing(6)
    return a


def plot():
    p = pg.PlotWidget(background="#0c1624")
    p.setMinimumSize(170, 84)
    p.showGrid(x=True, y=True, alpha=0.2)
    p.getAxis("left").setWidth(58)
    p.setCursor(C.Qt.CrossCursor)
    p.getViewBox().setMenuEnabled(False)
    return p


def short(k):
    t, _, f = k.partition(".")
    if t in ("height_reference_status", "height_conversion"):
        return {"fault": "故障", "protection": "保护"}.get(f, describe(k)[0] or f)
    if t == "vehicle_height" or t.startswith("offboard_motion_"):
        return (
            {
                "vehicle_height": "高度",
                "offboard_motion_status": "状态",
                "offboard_motion_setpoint": "请求",
                "offboard_motion_output": "下发",
            }[t]
            + " / "
            + (describe(k)[0] or f)
        )
    return (
        {
            SP: "目标",
            RATE: "角速度",
            ATT: "姿态",
            ATT + "_setpoint": "目标姿态",
            MOT: "电机",
            TOR: "力矩",
            POS: "位置",
            POS + "_setpoint": "位置目标",
            "math": "计算",
        }.get(t, t)
        + " / "
        + f
    )


def specs(keys, name):
    return dict(
        title=name,
        curves=[
            dict(
                key=k,
                color=COLORS[i % len(COLORS)],
                alias=short(k),
                unit="原值",
                show=True,
            )
            for i, k in enumerate(keys)
        ],
    )


def builtin():
    out = {}

    def add(name, *groups):
        out[name] = [specs(ks, title) for title, ks in groups]

    def keys(t, items):
        return [t + "." + f for f in items.split()]

    def v(t, n="xyz", num=3):
        return [f"{t}.{n}[{i}]" for i in range(num)]

    speed = keys(POS, "vx vy vz")
    ratexy = v(RATE)
    gyro = keys("sensor_gyro", "x y z")
    motors = v(MOT, "control", 4)
    add(
        "飞行状态总览",
        ("姿态 · rad", keys(ATT, "roll pitch yaw")),
        ("速度 · m/s", speed),
        ("电机指令", motors),
    )
    add(
        "IMU 原始数据",
        ("陀螺仪 · rad/s", gyro),
        ("加速度 · m/s²", keys("sensor_accel", "x y z")),
    )
    add(
        "双 IMU 对比",
        *[
            (
                f"陀螺仪 {i.upper()} · 实例 0 / 1",
                ["sensor_gyro." + i, "sensor_gyro#1." + i],
            )
            for i in "xyz"
        ],
    )
    add(
        "IMU 滤波对照",
        *[
            (f"{k} 轴 · 原始 / 控制反馈", [gyro[i], ratexy[i]])
            for i, k in enumerate("XYZ")
        ],
    )
    add("机械振动", ("角速度", gyro), ("加速度", keys("sensor_accel", "x y z")))
    add(
        "EKF2 融合状态",
        (
            "创新检验比",
            keys("estimator_status", "vel_test_ratio pos_test_ratio hgt_test_ratio"),
        ),
        ("位置有效性", keys(POS, "xy_valid z_valid")),
    )
    for name, topic, fields in [
        ("位置环", POS, "x y z"),
        ("速度环", POS, "vx vy vz"),
        ("姿态环", ATT, "roll pitch yaw"),
    ]:
        add(
            name,
            *[
                (name + " / " + k, [topic + "_setpoint." + k, topic + "." + k])
                for k in fields.split()
            ],
        )
    add(
        "角速度环",
        *[
            (name + "  ·  rad/s", [SP + "." + k, ratexy[i]])
            for i, (k, name) in enumerate(
                zip(["roll", "pitch", "yaw"], ["滚转 Roll", "俯仰 Pitch", "偏航 Yaw"])
            )
        ],
    )
    h = "height_reference_status"
    a = "height_conversion"
    add(
        "高度与有效性",
        ("净空 ↑ / 原始测距 · m", keys(h, "agl raw_distance")),
        ("工作、起飞与 Home · NED ↓ m", keys(h, "work_rel launch_rel home_rel")),
        ("海拔 ↑ · m", keys(h, "amsl")),
    )
    add(
        "高度目标与保护",
        ("本地 Z · NED ↓ m", keys(a, "converted_z applied_z") + [POS + ".z"]),
        ("参考输入 / 离地净空 ↑ · m", [a + ".input_z", h + ".agl"]),
        ("失效与保护", keys(a, "fault protection")),
    )
    add(
        "板外运动链路",
        (
            "水平速度 · m/s",
            keys("trajectory_setpoint", "velocity[0] velocity[1]") + speed[:2],
        ),
        (
            "目标 / 控制 / 反馈 Z ↓ m",
            ["trajectory_setpoint.position[2]", POS + "_setpoint.z", POS + ".z"],
        ),
        ("航向角速度 · rad/s", ["trajectory_setpoint.yawspeed", RATE + ".xyz[2]"]),
    )
    add(
        "高度控制",
        (
            "本地 Z · m",
            [a + ".converted_z", a + ".applied_z", POS + ".z", POS + "_setpoint.z"],
        ),
        ("垂向速度 · m/s", [POS + ".vz", POS + "_setpoint.vz"]),
    )
    add("电机与分配", ("电机输出", motors), ("力矩指令", v(TOR)))
    add("定点漂移", ("水平位置", keys(POS, "x y")), ("水平速度", speed[:2]))
    add(
        "遥控与响应",
        ("遥控输入", keys("manual_control_setpoint", "roll pitch yaw throttle")),
        ("角速度", ratexy),
    )
    add(
        "系统运行状态",
        ("负载", keys("cpuload", "load ram_usage")),
        ("电池", keys("battery_status", "voltage_v current_a")),
    )
    return out


class Chart(W.QWidget):
    def __init__(self, main, spec):
        super().__init__()
        self.m = main
        self.spec = spec
        lay = vertical(self)
        self.p = plot()
        self.p.setClipToView(True)
        self.p.setDownsampling(auto=True, mode="peak")
        self.legend = self.p.addLegend(
            offset=(8, 6),
            labelTextSize="9pt",
            colCount=2,
            verSpacing=-4,
            brush=pg.mkBrush(18, 35, 54, 200),
        )
        self.cursor = pg.InfiniteLine(0, pen=pg.mkPen("#89a7ca", style=C.Qt.DashLine))
        self.p.addItem(self.cursor, ignoreBounds=True)
        self.lines = [
            pg.InfiniteLine(pos=0, movable=True, pen=pg.mkPen(c, width=1.4))
            for c in ["#ffb760", "#b693ff"]
        ]
        for l in self.lines:
            self.p.addItem(l, ignoreBounds=True)
            l.hide()
        self.vb = self.p.getViewBox()
        self.vb.sigRangeChangedManually.connect(self.manual)
        self.info = W.QLabel("")
        self.info.setObjectName("hint")
        self.info.setMinimumWidth(30)
        self.info.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
        self.p.scene().sigMouseMoved.connect(self.hover)
        self.p.scene().sigMouseClicked.connect(self.click)
        self.follow = True
        self.series = []
        self.rebuild()
        lay.addWidget(self.p, 1)
        lay.addLayout(
            row(
                self.info,
                btn("＋", self.add, "将勾选变量追加到本图"),
                btn("双标", self.mark),
                btn("跟随", self.reset),
                btn("设置", self.edit),
                btn("放大", self.maximize),
            )
        )

    def maximize(self):
        d = self.parentWidget()
        if d.isFloating():
            d.showNormal()
            d.setFloating(False)
        else:
            d.setFloating(True)
            d.showMaximized()

    def manual(self, *_):
        self.follow = False

    def reset(self):
        self.follow = True
        self.vb.enableAutoRange(axis="y")
        self.update_data()

    def add(self):
        for k in self.m.selected():
            if k not in self.keys():
                self.spec["curves"].append(specs([k], "")["curves"][0])
                self.spec["curves"][-1]["color"] = COLORS[
                    (len(self.spec["curves"]) - 1) % len(COLORS)
                ]
        self.rebuild()
        self.m.subscribe()

    def keys(self):
        return [c["key"] for c in self.spec["curves"]]

    def rebuild(self):
        for _, l in self.series:
            self.p.removeItem(l)
        self.legend.clear()
        self.series = []
        for c in self.spec["curves"]:
            if not c["show"]:
                continue
            unit = describe(c["key"])[1] if c["unit"] == "原值" else c["unit"]
            l = self.p.plot(
                name=c["alias"] + (" · " + unit if unit else ""),
                pen=pg.mkPen(c["color"], width=1.55),
                connect="finite",
            )
            self.series.append((c, l))

    def mark(self):
        a, b = self.vb.viewRange()[0]
        show = not self.lines[0].isVisible()
        for l, x in zip(self.lines, [a + 0.25 * (b - a), a + 0.75 * (b - a)]):
            l.setValue(x)
            l.setVisible(show)

    def hover(self, pos):
        if self.p.sceneBoundingRect().contains(pos):
            x = self.vb.mapSceneToView(pos).x()
            self.cursor.setValue(x)
            self.readout(x)

    def click(self, event):
        if event.double():
            self.m.seek(self.vb.mapSceneToView(event.scenePos()).x())

    def readout(self, x):
        vals = [f"{x:.3f} s"]
        for c, l in self.series:
            t, y = l.getOriginalDataset()
            if t is not None and len(t):
                i = t.searchsorted(x, "right") - 1
                if (
                    i < 0
                    or not np.isfinite(y[i])
                    or x - t[i] > max(0.25, 3 * (t[i] - t[i - 2]) if i > 1 else 0)
                ):
                    vals.append(c["alias"] + " —")
                    continue
                vals.append(f"{c['alias']} {y[i]:.4g}")
        self.info.setText("    ".join(vals))
        self.info.setToolTip(self.info.text())

    def update_data(self):
        if not self.isVisible():
            return
        lo, hi = self.m.bounds()
        if self.follow:
            self.p.setXRange(lo, hi, padding=0)
        else:
            lo, hi = self.vb.viewRange()[0]
        for c, l in self.series:
            t, y = self.m.s.observed(c["key"], lo, hi)
            if self.m.s.live and len(t) and t[-1] > self.m.now:
                stop = t.searchsorted(self.m.now, "right")
                t = t[:stop]
                y = y[:stop]
            unit = c["unit"]
            factor = {
                "°": 180 / np.pi,
                "°/s": 180 / np.pi,
                "g": 1 / 9.80665,
                "cm": 100,
                "mm": 1000,
                "ms": 0.001,
                "s": 1e-6,
                "高度 ↑": -1,
            }.get(unit, 1)
            y = np.asarray(y, dtype=float) * factor
            if len(t) > 3:
                holes = np.where(np.diff(t) > 3.5 / max(0.001, rate(t)))[0] + 1
                if len(holes):
                    y = np.insert(y, holes, np.nan)
                    t = np.insert(t, holes, t[holes])
            l.setData(t, y)
        self.cursor.setValue(self.m.now)
        if self.lines[0].isVisible():
            a, b = [l.value() for l in self.lines]
            text = f"Δt {b - a:.5f} s"
            for c, l in self.series:
                t, y = l.getOriginalDataset()
                if t is not None and len(t):
                    text += f"   Δ{c['alias']} {np.interp(b, t, y) - np.interp(a, t, y):.4g}"
            self.info.setText(text)
            self.info.setToolTip(text)
        else:
            self.readout(self.m.now)

    def edit(self):
        d = W.QDialog(self)
        d.setWindowTitle("图表设置")
        lay = vertical(d)
        title = W.QLineEdit(self.spec["title"])
        low, high = W.QLineEdit(), W.QLineEdit()
        auto = W.QCheckBox("自动 Y 轴")
        auto.setChecked(True)
        lay.addLayout(row(title, auto, low, high))
        grid = W.QGridLayout()
        lay.addLayout(grid)
        controls = []
        for i, c in enumerate(self.spec["curves"]):
            show = W.QCheckBox(c["key"])
            show.setChecked(c["show"])
            name = W.QLineEdit(c["alias"])
            unit = combo(["原值", "°", "°/s", "cm", "mm", "g", "s", "ms", "高度 ↑"])
            unit.setCurrentText(c["unit"])
            color = W.QLineEdit(c["color"])
            color.setMaximumWidth(78)

            def choose(w=color):
                col = W.QColorDialog.getColor(G.QColor(w.text()), d)
                if col.isValid():
                    w.setText(col.name())

            remove = W.QCheckBox("移除")
            for j, widget in enumerate(
                (show, name, unit, color, btn("选色", choose), remove)
            ):
                grid.addWidget(widget, i, j)
            controls.append((show, name, unit, color, remove))
        lay.addLayout(
            row(
                btn(
                    "删除此图",
                    lambda: (d.reject(), self.m.remove_chart(self.parentWidget())),
                ),
                None,
                btn("应用", d.accept),
            )
        )
        if d.exec():
            self.spec["title"] = title.text()
            self.parentWidget().setWindowTitle(title.text())
            self.spec["curves"] = [
                dict(
                    key=h.text(),
                    alias=n.text(),
                    unit=u.currentText(),
                    color=c.text() if G.QColor(c.text()).isValid() else COLORS[0],
                    show=h.isChecked(),
                )
                for h, n, u, c, r in controls
                if not r.isChecked()
            ]
            self.rebuild()
            self.reset()
            if not auto.isChecked():
                try:
                    self.p.setYRange(float(low.text()), float(high.text()), padding=0)
                except ValueError:
                    self.m.note("纵轴范围无效，使用自动范围")
            self.m.subscribe()


class Frequency(W.QWidget):
    def __init__(self, m):
        super().__init__()
        self.m = m
        lay = vertical(self)
        self.type = combo(["FFT 幅值", "PSD", "时频图", "瀑布图"])
        self.n = combo([128, 256, 512, 1024, 2048, 4096, 8192, 16384], 3)
        self.win = combo(["hann", "hamming", "blackman", "boxcar", "flattop"])
        self.log = W.QCheckBox("对数 Y")
        self.low = W.QDoubleSpinBox()
        self.high = W.QDoubleSpinBox()
        for box in (self.low, self.high):
            box.setRange(0, 100000)
            box.setSuffix(" Hz")
        self.high.setSpecialValueText("Nyquist")
        lay.addLayout(row(self.type, self.n, self.win, self.log))
        lay.addLayout(row(self.low, self.high, btn("导出频谱", self.save)))
        self.p = plot()
        self.p.addLegend(offset=(5, 2))
        self.msg = W.QLabel()
        self.msg.setWordWrap(True)
        self.msg.setMaximumHeight(68)
        self.msg.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        self.msg.setObjectName("hint")
        lay.addWidget(self.p, 1)
        lay.addWidget(self.msg)
        self.output = []

    def save(self):
        if self.output:
            self.m.csv(["key", "frequency_hz", "value", "mode"], self.output)

    def refresh(self):
        if not self.isVisible():
            return
        self.p.clear()
        self.output = []
        mode = self.type.currentIndex()
        self.p.setLogMode(False, self.log.isChecked() and mode < 2)
        self.p.setLabel("bottom", "时间 / s" if mode == 2 else "频率 / Hz")
        self.p.setLabel(
            "left", ["幅值", "功率 / Hz", "频率 / Hz", "时间切片 · dB"][mode]
        )
        notes = []
        for i, k in enumerate(self.m.selected()[: 1 if mode >= 2 else 8]):
            pair = self.m.s.observed(k, *self.m.interval())
            try:
                f, y, x, z, note = spectrum(
                    pair, int(self.n.currentText()), self.win.currentText(), mode == 1
                )
                use = (f >= self.low.value()) & (f <= (self.high.value() or f[-1]))
                f, y, z = f[use], y[use], z[use]
                if not len(f):
                    raise ValueError("频率范围超出奈奎斯特频率")
                peaks = find_peaks(y)[0]
                peaks = peaks[np.argsort(-y[peaks])[:3]]
                notes.append(
                    short(k)
                    + "  "
                    + note
                    + "   峰值 "
                    + ", ".join(f"{f[j]:.2f} Hz ({y[j]:.3g})" for j in peaks)
                )
                self.output.extend(
                    zip([k] * len(f), f, y, [self.type.currentText()] * len(f))
                )
                if mode < 2:
                    self.p.plot(f, y, pen=pg.mkPen(COLORS[i], width=1.6), name=short(k))
                elif mode == 2:
                    img = pg.ImageItem(z.T, axisOrder="col-major")
                    img.setLookupTable(pg.colormap.get("viridis").getLookupTable())
                    self.p.addItem(img)
                    dt = x[1] - x[0] if len(x) > 1 else 0.1
                    df = f[1] - f[0] if len(f) > 1 else 1
                    img.setRect(
                        C.QRectF(x[0] - dt / 2, f[0] - df / 2, dt * len(x), df * len(f))
                    )
                else:
                    ix = np.linspace(0, len(x) - 1, min(30, len(x))).astype(int)
                    for j, n in enumerate(ix):
                        self.p.plot(
                            f,
                            z[:, n] + j * 8,
                            pen=pg.mkPen(
                                pg.colormap.get("viridis").map(
                                    float((j + 1) / len(ix)), mode="qcolor"
                                )
                            ),
                        )
            except ValueError as ex:
                notes.append(k + "  " + str(ex))
        self.msg.setText(
            "\n".join(notes) or "请在变量树勾选曲线，时频图和瀑布图仅显示首条"
        )
        self.msg.setToolTip("\n".join(notes))
        self.p.enableAutoRange()


class Flight(W.QWidget):
    def __init__(self, m):
        super().__init__()
        self.m = m
        l = vertical(self)
        self.scene = Scene()
        # Keep camera changes inside this widget, with no popup or nested focus change.
        self.camera_group = W.QButtonGroup(self)
        self.camera_buttons = {}
        for name in ("跟随", "全景", "俯视", "侧视"):
            button = W.QPushButton(name)
            button.setObjectName("camera")
            button.setCheckable(True)
            button.setCursor(C.Qt.PointingHandCursor)
            self.camera_group.addButton(button)
            self.camera_buttons[name] = button
        self.camera_buttons["跟随"].setChecked(True)
        self.camera_group.buttonClicked.connect(self.switch_camera)
        l.addLayout(row(*self.camera_buttons.values()))
        ghost = W.QCheckBox("目标")
        ghost.setChecked(True)
        arrows = W.QCheckBox("矢量")
        arrows.setChecked(True)
        scale = W.QDoubleSpinBox()
        scale.setRange(0.1, 10)
        scale.setValue(1)
        scale.setSingleStep(0.1)
        scale.setPrefix("×")
        ghost.toggled.connect(lambda x: setattr(self.scene, "ghost", x))
        arrows.toggled.connect(lambda x: setattr(self.scene, "arrows", x))
        scale.valueChanged.connect(lambda x: setattr(self.scene, "model_scale", x))
        l.addLayout(row(ghost, arrows, None, scale, btn("模型", self.model)))
        l.addWidget(self.scene, 1)
        self.xy = plot()
        self.xy.setAspectLocked()
        self.xy.setLabel("bottom", "东 / m")
        self.xy.setLabel("left", "北 / m")
        self.xy.setMaximumHeight(210)
        self.xy.hide()
        l.addWidget(self.xy)
        self.info = W.QLabel()
        self.info.setObjectName("hint")
        self.info.setMinimumWidth(5)
        self.info.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
        l.addLayout(row(self.info, None, btn("XY 轨迹", self.toggle)))

    def switch_camera(self, button):
        self.scene.preset(button.text())

    def toggle(self):
        self.xy.setVisible(not self.xy.isVisible())

    def model(self):
        f, _ = W.QFileDialog.getOpenFileName(
            self, "导入模型 · FRD 坐标", "", "Mesh (*.obj *.stl *.glb *.ply)"
        )
        if f:
            try:
                self.scene.model(f)
            except Exception as e:
                self.m.note(str(e))

    def refresh(self, slow):
        if not self.isVisible():
            return
        s = self.m.s
        now = self.m.now
        self.scene.s = s
        self.scene.now = now
        if slow:
            self.scene.trails = tracks(s, 0, now)
            if self.xy.isVisible():
                self.xy.clear()
                for i, a in enumerate(self.scene.trails):
                    if len(a):
                        self.xy.plot(a[:, 0], a[:, 1], pen=COLORS[i], connect="finite")
            vals = [s.value(POS + "." + k, now) for k in ["vx", "vy", "vz"]]
            self.info.setText(
                f"速度 {np.linalg.norm(vals):.2f} m/s  ·  剩余 {s.value('battery_status.remaining', now) * 100:.0f}%".replace(
                    "nan", "—"
                )
            )
        self.scene.request_frame(force=self.m.dirty)

"""HYSONIX FlightScope · desktop application."""

import sys, os, time, csv, json, copy, queue, threading, traceback
from pathlib import Path
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
import diagnostics, adapters
from connections import Connections, profiles
import pyqtgraph as pg
import numpy as np
from data import (
    validity,
    Source,
    load,
    demo,
    TOPICS,
    describe,
    rate,
    ATT,
    POS,
    MOT,
    RATE,
    SP,
)
from panels import (
    Chart,
    Flight,
    Frequency,
    builtin,
    btn,
    row,
    combo,
    vertical,
    specs,
    COLORS,
)
from link import Link, Recorder, append

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
DEFAULTS = ROOT / "templates"
RUNTIME = Path(
    os.getenv("FLIGHTSCOPE_HOME")
    or (
        Path(
            os.environ.get("LOCALAPPDATA")
            or os.environ.get("XDG_CONFIG_HOME")
            or Path.home() / ".config"
        )
        / "HYSONIX"
        / "FlightScope2"
    )
)
RUNTIME.mkdir(parents=True, exist_ok=True)


def savepath(parent, name, mask):
    RUNTIME.mkdir(exist_ok=True)
    return W.QFileDialog.getSaveFileName(parent, "保存", str(RUNTIME / name), mask)[0]


class Main(W.QMainWindow):
    def __init__(self, initial=None):
        super().__init__()
        self.setWindowTitle("HYSONIX   /   FlightScope   2.0.1")
        self.resize(1560, 950)
        self.setMinimumSize(980, 640)
        self.setDockNestingEnabled(True)
        self.setAnimated(False)
        self.setDockOptions(
            W.QMainWindow.AllowNestedDocks | W.QMainWindow.AllowTabbedDocks
        )
        self.s = Source()
        self.now = 0.0
        self.running = True
        self.online = False
        self.link = None
        self.rec = Recorder()
        self.charts = []
        self.counter = 0
        self.nodes = {}
        self.rates = {}
        self.favs = set()
        self.marks = []
        self.busy = False
        self.lastslow = 0.0
        self.dirty = True
        self.jobs = queue.Queue()
        self.dark = True
        self.config = RUNTIME / "settings.json"
        self.forms = builtin()
        if self.config.exists():
            try:
                opts = json.loads(self.config.read_text("utf8"))
                self.dark = opts["dark"]
                self.favs = set(opts["favs"])
            except (KeyError, ValueError):
                pass
        self.build()
        self.theme()
        self.use(initial or demo())
        self.tick_time = time.monotonic()
        self.timer = C.QTimer(self)
        self.timer.setTimerType(C.Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)

    def dock(self, title, widget, side, ref=None):
        d = W.QDockWidget(title, self)
        d.setObjectName("dock" + str(self.counter))
        self.counter += 1
        d.setWidget(widget)
        self.addDockWidget(side, d)
        if ref:
            self.splitDockWidget(ref, d, C.Qt.Vertical)
        d.visibilityChanged.connect(self.changed)
        return d

    def changed(self, *_):
        self.dirty = True

    def bar(self, side, items):
        t = W.QToolBar()
        t.setMovable(False)
        self.addToolBar(side, t)
        widget = W.QWidget()
        layout = row(*items)
        layout.setContentsMargins(9, 4, 9, 4)
        widget.setLayout(layout)
        widget.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Preferred)
        t.addWidget(widget)
        return t

    def build(self):
        self.filemenu = self.menuBar().addMenu("文件")
        self.viewmenu = self.menuBar().addMenu("视图")
        self.tools = self.menuBar().addMenu("分析")
        self.tpl = self.menuBar().addMenu("模板")
        self.source = W.QLabel()
        self.source.setObjectName("badge")
        self.source.setFixedWidth(164)
        self.source.setSizePolicy(W.QSizePolicy.Fixed, W.QSizePolicy.Fixed)
        self.ip = W.QLineEdit("192.168.144.211")
        self.ip.setMaximumWidth(130)
        self.port = W.QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(14660)
        self.profiles = profiles(RUNTIME)
        self.profile = self.profiles["items"][self.profiles["last"]]
        self.ip.setText(self.profile["host"])
        self.port.setValue(self.profile["port"])
        self.network = btn("连接设置", self.options)
        self.connectBtn = btn("连接飞控", self.connect_board)
        self.connectBtn.setObjectName("primary")
        self.recordBtn = btn("● 录制", self.record)
        self.recordBtn.setToolTip("只录制实时链路；模拟和日志可导出当前窗口")
        self.templates = combo(self.forms.keys())
        self.templates.setCurrentText("角速度环")
        self.templates.activated.connect(
            lambda _: self.apply_template(self.templates.currentText())
        )
        brand = W.QLabel("  FlightScope  ")
        brand.setObjectName("brand")
        self.bar(
            C.Qt.TopToolBarArea,
            [
                brand,
                self.source,
                self.network,
                self.ip,
                self.port,
                self.connectBtn,
                btn("打开日志", self.open_file),
                btn("模拟", self.sim),
                self.recordBtn,
                None,
                self.templates,
                btn("＋ 图表", self.new_chart),
                btn("频谱", self.toggle_fft),
                btn("三维", self.toggle_flight),
            ],
        )
        self.diag_page = None
        self.addToolBarBreak(C.Qt.TopToolBarArea)
        self.readouts = [W.QLabel("—") for _ in range(4)]
        self.diagbar = self.bar(
            C.Qt.TopToolBarArea,
            [
                self.readouts[0],
                None,
                self.readouts[1],
                None,
                self.readouts[2],
                None,
                self.readouts[3],
            ],
        )
        self.diagbar.hide()
        menu = self.menuBar().addMenu("高度与板外")
        for name in diagnostics.PAGES:
            menu.addAction(name, lambda checked=False, n=name: self.apply_template(n))
        self.playBtn = btn("暂停", self.play)
        self.playBtn.setObjectName("primary")
        self.clock = W.QLabel()
        self.clock.setMinimumWidth(136)
        self.slider = W.QSlider(C.Qt.Horizontal)
        self.slider.setRange(0, 100000)
        self.slider.sliderPressed.connect(lambda: self.set_play(False))
        self.slider.sliderMoved.connect(lambda v: self.seek(self.s.end * v / 100000))
        self.speed = combo(["0.1", "0.25", "0.5", "1", "2", "5", "10"], 3)
        self.span = combo(["1", "2", "5", "10", "30", "60", "120", "300"], 3)
        self.span.setEditable(True)
        self.span.setMaximumWidth(74)
        self.span.currentTextChanged.connect(self.changed)
        self.fps = combo(["15", "30", "60"], 1)
        self.fps.currentTextChanged.connect(
            lambda v: self.timer.setInterval(round(1000 / int(v)))
        )
        self.markers = combo(["事件标记"])
        self.markers.setMaximumWidth(130)
        self.markers.activated.connect(
            lambda i: self.seek(self.marks[i - 1][0]) if i else None
        )
        self.bar(
            C.Qt.BottomToolBarArea,
            [
                self.playBtn,
                btn("上帧", lambda: self.step(-1), "前一个样本"),
                btn("下帧", lambda: self.step(1), "后一个样本"),
                self.clock,
                self.slider,
                self.speed,
                "×",
                "窗口",
                self.span,
                "s",
                self.fps,
                "FPS",
                btn("＋标记", self.mark),
                self.markers,
            ],
        )
        self.status = W.QLabel()
        self.status.setObjectName("hint")
        self.statusBar().addPermanentWidget(self.status, 1)
        self.alert = W.QLabel()
        self.alert.setStyleSheet("color:#e9a23b")
        self.alert.setMaximumWidth(560)
        self.statusBar().addPermanentWidget(self.alert)
        self.notice = C.QTimer(self)
        self.notice.setSingleShot(True)
        self.notice.timeout.connect(self.alert.clear)
        box = W.QWidget()
        lay = vertical(box)
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("搜索话题、字段或中文名")
        self.search.textChanged.connect(self.filter)
        self.star = W.QCheckBox("收藏")
        self.star.toggled.connect(self.filter)
        self.only = W.QCheckBox("已选")
        self.only.toggled.connect(self.filter)
        self.hz = W.QSpinBox()
        self.hz.setRange(1, 1000)
        self.hz.setValue(100)
        self.hz.setSuffix(" Hz")
        self.tree = W.QTreeWidget()
        self.tree.setHeaderLabels(["变量 / 实例", "数值", "实测 Hz"])
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(13)
        self.tree.setColumnWidth(0, 174)
        self.tree.setColumnWidth(1, 75)
        self.tree.header().setStretchLastSection(False)
        self.tree.setColumnWidth(2, 65)
        self.tree.setHorizontalScrollMode(W.QAbstractItemView.ScrollPerPixel)
        self.tree.itemChanged.connect(
            lambda it, col: self.checked() if col == 0 else None
        )
        self.tree.itemDoubleClicked.connect(self.one_rate)
        self.tree.setContextMenuPolicy(C.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context)
        self.count = W.QLabel("变量")
        self.count.setObjectName("hint")
        lay.addLayout(
            row(self.search, btn("☆", self.favorite, "收藏或取消收藏当前字段"))
        )
        lay.addLayout(row(self.only, self.star, None, btn("清选", self.clear_checks)))
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.count)
        lay.addLayout(
            row(self.hz, btn("批量频率", self.batch), btn("ƒx 计算", self.math))
        )
        box.setMinimumWidth(254)
        box.setMaximumWidth(373)
        self.treeDock = self.dock("数据源   /   uORB", box, C.Qt.LeftDockWidgetArea)
        self.flight = Flight(self)
        self.flightDock = self.dock(
            "飞行视图   /   3D", self.flight, C.Qt.RightDockWidgetArea
        )
        self.fft = Frequency(self)
        self.fftDock = self.dock(
            "频谱分析   /   勾选变量",
            self.fft,
            C.Qt.RightDockWidgetArea,
            self.flightDock,
        )
        self.fftDock.hide()
        self.flightDock.visibilityChanged.connect(self.subscribe)
        for d in (self.treeDock, self.flightDock, self.fftDock):
            self.viewmenu.addAction(d.toggleViewAction())
        for menu, actions in [
            (
                self.filemenu,
                [
                    ("打开 ULog / 录制 CSV", self.open_file),
                    ("导出窗口 CSV", self.export),
                    ("保存截图", self.shot),
                    ("飞控参数", self.params),
                    ("导出事件标记", self.save_marks),
                ],
            ),
            (
                self.viewmenu,
                [
                    ("切换深色与浅色", self.switch),
                    ("缓存时长", self.cache_set),
                    ("恢复界面布局", self.layout_reset),
                ],
            ),
            (
                self.tools,
                [
                    ("新增曲线窗口", self.new_chart),
                    ("数学运算", self.math),
                    ("数据统计", self.statistics),
                    ("飞行状态总览", self.overview),
                    ("分析范围", self.region),
                    ("清除分析范围", self.unregion),
                ],
            ),
            (
                self.tpl,
                [
                    ("保存当前模板", self.save_template),
                    ("导入模板", self.import_template),
                    (
                        "重新应用选中模板",
                        lambda: self.apply_template(self.templates.currentText()),
                    ),
                ],
            ),
        ]:
            for name, func in actions:
                menu.addAction(name).triggered.connect(
                    lambda checked=False, f=func: f()
                )
        self.cache = 300
        self.region_value = None
        self.menuBar().addAction("操作指南").triggered.connect(self.help)

    def help(self):
        W.QMessageBox.information(
            self,
            "FlightScope · 快捷操作",
            "选择数据源 → 勾选变量 → ＋ 图表，或在已有图表点 ＋。\n双击字段设置实时观测频率，右键收藏。模板会替换当前图表。\n拖动标题栏排列窗口，双击标题栏浮动。滚轮缩放，左键平移，双击曲线跳转时刻。\n“双标”开启两根测量线，“跟随”恢复时间同步。分析菜单可指定精确时间范围。\n频谱使用勾选的前 8 项，时频和瀑布使用第一项。采样上限取决于原始数据。\n三维左键旋转，右键平移，滚轮缩放。模型电机动画仅示意指令。\n实时暂停仅暂停显示。录制仍继续，缓存过期的样本无法回看。\n连接设置可以选择本机网卡、TCP + UDP 或纯 TCP。板端需启动 flight_scope。\n工作点和起飞点相对 Z 向下为正。图表设置可选“高度 ↑”反转显示。",
        )

    def theme(self):
        bg, panel, edge, fg, dim, accent, button = (
            (
                "#0a111d",
                "#101d2e",
                "#22354b",
                "#e0ecf7",
                "#95abc5",
                "#43d6c0",
                "#1b3047",
            )
            if self.dark
            else (
                "#edf2f7",
                "#ffffff",
                "#cedce9",
                "#16304b",
                "#48657f",
                "#087d72",
                "#e7eff7",
            )
        )
        self.setStyleSheet(f"""
        QWidget {{background:{panel};color:{fg};font-family:"Microsoft YaHei UI";font-size:12px;}}
        QMainWindow,QMenuBar,QToolBar,QStatusBar {{background:{bg};}}
        QMainWindow::separator {{background:{bg};width:6px;height:6px;}}
        QDockWidget::title {{background:{button};padding:6px;font-weight:bold;}}
        QToolBar {{border:0;padding:2px;}}
        QPushButton,QComboBox,QSpinBox,QDoubleSpinBox,QLineEdit {{border:1px solid {edge};background:{button};border-radius:4px;padding:4px 6px;min-height:17px;}}
        QLineEdit,QSpinBox,QDoubleSpinBox {{background:{bg};}}
        QPushButton:hover,QComboBox:hover {{border:1px solid {accent};}}
        QPushButton#camera:checked {{background:{accent};color:{bg};border:1px solid {accent};font-weight:bold;}}
        QPushButton#primary {{background:#38ccb4;color:#092427;font-weight:bold;}}
        QLabel#brand {{font-size:17px;font-weight:bold;color:{accent};}}
        QLabel#hint {{color:{dim};font-size:11px;}}
        QLabel#badge {{color:{accent};padding:3px;font-weight:bold;}}
        QHeaderView::section {{background:{bg};color:{dim};border:0;padding:6px;}}
        QTreeView,QTableWidget {{border:0;outline:0;alternate-background-color:{bg};}}
        QTreeView::item {{height:25px;}}
        QTreeView::item:selected,QMenu::item:selected {{background:{button};color:{accent};}}
        QMenu::item {{padding:6px 20px;}}
        QSlider::groove:horizontal {{height:4px;background:{edge};}}
        QSlider::sub-page:horizontal {{background:{accent};}}
        QSlider::handle:horizontal {{width:12px;margin:-5px 0;background:{accent};border-radius:6px;}}
        QSplitter::handle {{background:{edge};}}
        """)
        for w in self.findChildren(pg.PlotWidget):
            w.setBackground("#0c1624" if self.dark else "#ffffff")
            for axis in ["left", "bottom"]:
                w.getAxis(axis).setTextPen(dim)
                w.getAxis(axis).setPen(dim)
            le = w.getPlotItem().legend
            if le:
                le.setLabelTextColor(fg)
                le.setBrush(
                    pg.mkBrush(18, 35, 54, 205)
                    if self.dark
                    else pg.mkBrush(242, 248, 255, 220)
                )

    def switch(self):
        self.dark = not self.dark
        self.theme()

    def note(self, txt):
        self.alert.setText(str(txt)[:85])
        self.alert.setToolTip(str(txt))
        self.notice.start(9000)

    def clear_checks(self):
        self.select([])

    def select(self, keys):
        self.tree.blockSignals(True)
        for k, it in self.nodes.items():
            it.setCheckState(0, C.Qt.Checked if k in keys else C.Qt.Unchecked)
        self.tree.blockSignals(False)
        self.checked()
        self.filter()

    def selected(self):
        return [k for k, it in self.nodes.items() if it.checkState(0) == C.Qt.Checked]

    def checked(self, *args):
        if self.only.isChecked():
            self.filter()
        self.count.setText(
            f"{len(self.selected())} 已勾选   /   {len(self.nodes)} 字段    ·   双击设频率"
        )
        self.subscribe()
        self.changed()

    def context(self, pos):
        it = self.tree.itemAt(pos)
        if it and it.parent():
            self.tree.setCurrentItem(it)
            menu = W.QMenu(self)
            menu.addAction("设置频率", lambda: self.one_rate(it))
            menu.addAction("收藏 / 取消", self.favorite)
            menu.exec(self.tree.viewport().mapToGlobal(pos))

    def favorite(self):
        it = self.tree.currentItem()
        if it and it.parent():
            key = it.data(0, 256)
            self.favs.symmetric_difference_update([key])
            self.filter()

    def one_rate(self, it, *_):
        if it and it.parent():
            k = it.data(0, 256)
            v, ok = W.QInputDialog.getInt(
                self, "观测频率", k + "  ·  Hz", self.rates.get(k, 100), 1, 1000
            )
            if ok:
                self.set_rate(k, v)
                self.subscribe()

    def batch(self):
        for k in self.selected():
            self.set_rate(k, self.hz.value())
        self.subscribe()
        self.note("已设置观测请求。仅实时模式生效，不改变原始采样率")

    def set_rate(self, k, v):
        self.rates[k] = v
        self.nodes[k].setToolTip(1, f"请求 {v} Hz")
        self.nodes[k].setText(0, self.nodes[k].text(0).split("  @")[0] + f"  @{v}")

    def tree_build(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        self.nodes = {}
        parents = {}
        for k, dtype in sorted(self.s.catalog.items()):
            t, _, f = k.partition(".")
            if t not in parents:
                cn = TOPICS.get(t.split("#")[0], "")
                p = W.QTreeWidgetItem(self.tree, [cn + "  " + t if cn else t])
                p.setToolTip(
                    0,
                    t
                    + "  "
                    + cn
                    + (" · 有实例" if t in self.s.available else " · 目录快照未发布"),
                )
                p.setForeground(
                    0, G.QColor("#24b6a4" if t in self.s.available else "#758798")
                )
                parents[t] = p
            name, unit = describe(k)
            it = W.QTreeWidgetItem(
                parents[t], [(name + "  " + f if name else f), "—", "—"]
            )
            it.setCheckState(0, C.Qt.Unchecked)
            it.setData(0, 256, k)
            it.setToolTip(0, f"{k}\n{name}   {unit}   {dtype}\n双击设置实时请求频率")
            self.nodes[k] = it
            if k in self.rates:
                self.set_rate(k, self.rates[k])
        self.tree.blockSignals(False)

    def filter(self, *_):
        q = self.search.text().strip().lower()
        self.tree.setUpdatesEnabled(False)
        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            p = self.tree.topLevelItem(i)
            anyshow = False
            for j in range(p.childCount()):
                it = p.child(j)
                k = it.data(0, 256)
                show = (
                    (not self.star.isChecked() or k in self.favs)
                    and (not self.only.isChecked() or it.checkState(0) == C.Qt.Checked)
                    and q in (p.text(0) + " " + it.toolTip(0)).lower()
                )
                it.setHidden(not show)
                anyshow |= show
            p.setHidden(not anyshow)
            if anyshow and (q or self.only.isChecked() or self.star.isChecked()):
                p.setExpanded(True)
        self.tree.blockSignals(False)
        self.tree.setUpdatesEnabled(True)

    def use(self, s):
        self.s = s
        self.online = s.live
        self.region_value = None
        self.arrival = time.monotonic()
        title = (
            "● 在线  " if s.live else "" if s.label.startswith("模拟") else "回放  "
        ) + s.label
        self.source.setText(
            self.source.fontMetrics().elidedText(title, C.Qt.ElideMiddle, 153)
        )
        self.source.setToolTip(s.label)
        self.recordBtn.setEnabled(s.live)
        self.marks = []
        self.markers.clear()
        self.markers.addItem("事件标记")
        self.now = 0 if s.live else min(10, s.end)
        self.speed.setEnabled(not s.live)
        self.set_play(s.live or s.label.startswith("模拟飞行"))
        self.tree_build()
        self.apply_template(self.templates.currentText())
        for t in [RATE, SP]:
            it = self.nodes.get(t + (".roll" if t == SP else ".xyz[0]"))
            if it:
                it.parent().setExpanded(True)
        first = next(
            (it for it in self.nodes.values() if it.checkState(0) == C.Qt.Checked), None
        )
        if first:
            self.tree.scrollToItem(first, W.QAbstractItemView.PositionAtCenter)
        self.layout_reset()
        self.changed()

    def layout_reset(self):
        self.treeDock.show()
        self.flightDock.show()
        C.QTimer.singleShot(0, self.balance_docks)

    def balance_docks(self):
        for dock in [self.treeDock, self.flightDock, *self.charts]:
            dock.setFloating(False)
        self.resizeDocks(
            [self.treeDock, *self.charts[:1], self.flightDock],
            [335, 760, 425],
            C.Qt.Horizontal,
        )
        if self.charts:
            self.resizeDocks(self.charts, [230] * len(self.charts), C.Qt.Vertical)

    def chart(self, spec):
        ref = self.charts[-1] if self.charts else None
        widget = Chart(self, spec)
        d = self.dock(spec["title"], widget, C.Qt.RightDockWidgetArea, ref)
        if not ref:
            self.splitDockWidget(d, self.flightDock, C.Qt.Horizontal)
        self.charts.append(d)
        d.visibilityChanged.connect(self.subscribe)
        self.viewmenu.addAction(d.toggleViewAction())
        self.changed()
        return d

    def remove_chart(self, d):
        self.charts.remove(d)
        self.viewmenu.removeAction(d.toggleViewAction())
        self.removeDockWidget(d)
        d.deleteLater()
        self.subscribe()
        self.changed()

    def new_chart(self):
        if not self.selected():
            self.note("请先勾选至少一个变量")
            return
        self.chart(specs(self.selected(), "自定义图表 " + str(len(self.charts) + 1)))
        self.theme()
        self.subscribe()

    def apply_template(self, name):
        self.templates.setCurrentText(name)
        self.diag_page = name if name in diagnostics.PAGES else None
        self.diagbar.setVisible(bool(self.diag_page))
        missing = []
        valid = []
        for d in self.charts:
            self.viewmenu.removeAction(d.toggleViewAction())
            self.removeDockWidget(d)
            d.deleteLater()
        self.charts = []
        for spec in copy.deepcopy(self.forms[name]):
            for c in spec["curves"]:
                k = c["key"]
                if k in self.nodes:
                    valid.append(k)
                else:
                    missing.append(k)
            spec["curves"] = [c for c in spec["curves"] if c["key"] in self.nodes]
            if spec["curves"]:
                self.chart(spec)
        if not self.charts:
            self.chart(specs([], "暂无匹配数据 · 勾选变量后点 ＋"))
        self.select(valid)
        if self.diag_page and valid:
            self.tree.collapseAll()
            self.nodes[valid[0]].parent().setExpanded(True)
            self.tree.scrollToItem(
                self.nodes[valid[0]], W.QAbstractItemView.PositionAtCenter
            )
        if missing:
            self.note("缺失字段  " + "、".join(missing))
        self.theme()
        self.layout_reset()
        self.changed()
        if name == "机械振动":
            self.fftDock.show()

    def save_template(self):
        path = savepath(self, "自定义模板.json", "JSON (*.json)")
        if path:
            obj = dict(
                plots=[d.widget().spec for d in self.charts if not d.isHidden()],
                rates=self.rates,
                math=self.s.formulas,
            )
            Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), "utf8")
            name = Path(path).stem
            self.forms[name] = obj["plots"]
            if self.templates.findText(name) < 0:
                self.templates.addItem(name)

    def import_template(self):
        path, _ = W.QFileDialog.getOpenFileName(
            self, "导入模板", str(DEFAULTS), "JSON (*.json)"
        )
        if not path:
            return
        try:
            obj = json.loads(Path(path).read_text("utf8"))
            name = Path(path).stem
            for k, v in obj.get("rates", {}).items():
                self.rates[k] = min(1000, max(1, int(v)))
            for k, (e, ks) in obj.get("math", {}).items():
                if k.startswith("math."):
                    self.s.compute(k, e, ks)
            self.tree_build()
            self.forms[name] = obj["plots"]
            if self.templates.findText(name) < 0:
                self.templates.addItem(name)
            self.templates.setCurrentText(name)
            self.apply_template(name)
        except Exception as e:
            self.note(str(e))

    def toggle_fft(self):
        self.fftDock.setVisible(not self.fftDock.isVisible())
        self.changed()

    def toggle_flight(self):
        self.flightDock.setVisible(not self.flightDock.isVisible())
        self.subscribe()

    def subscribe(self, *_):
        if self.link is None or not self.s.live:
            return
        names = set(self.selected())
        for d in self.charts:
            if not d.isHidden():
                names.update(d.widget().keys())
        for k, (e, ks) in self.s.formulas.items():
            if k in names:
                names.update(ks)
        want = {k: self.rates.get(k, 100) for k in names}
        for t, f in [(ATT, "q"), (ATT + "_setpoint", "q_d")]:
            hz = max(
                [want.get(t + "." + coord, 0) for coord in ["roll", "pitch", "yaw"]]
            )
            if hz or not self.flightDock.isHidden():
                for i in range(4):
                    k = f"{t}.{f}[{i}]"
                    want[k] = max(
                        want.get(k, 0), hz, 30 if not self.flightDock.isHidden() else 0
                    )
        if not self.flightDock.isHidden():
            for t, fields in [
                (
                    POS,
                    "x y z vx vy vz ax ay az xy_valid z_valid xy_reset_counter z_reset_counter",
                ),
                (POS + "_setpoint", "x y z"),
                ("battery_status", "remaining"),
                (MOT, "control[0] control[1] control[2] control[3]"),
                ("vehicle_thrust_setpoint", "xyz[0] xyz[1] xyz[2]"),
            ]:
                for f in fields.split():
                    k = t + "." + f
                    want[k] = max(want.get(k, 0), 2 if f == "remaining" else 25)
        for k in diagnostics.keys(self.diag_page):
            if k in self.nodes:
                want[k] = max(want.get(k, 0), 10)
        for key in list(want):
            flag = validity(key)
            if flag:
                related = [k for k in want if validity(k) and validity(k)[0] == flag[0]]
                hz = max(want[k] for k in related)
                want[flag[0]] = max(hz, want.get(flag[0], 0))
                for k in related:
                    want[k] = want[flag[0]]
        self.link.want = want

    def options(self):
        if self.link:
            self.note("请先断开当前连接，再切换配置")
            return
        dlg = Connections(self, RUNTIME)
        if dlg.exec():
            self.profiles = profiles(RUNTIME)
            self.profile = self.profiles["items"][self.profiles["last"]]
            self.ip.setText(self.profile["host"])
            self.port.setValue(self.profile["port"])

    def connect_board(self):
        if self.link:
            self.disconnect()
            return
        p = self.profile
        p.update(host=self.ip.text().strip(), port=self.port.value())
        (RUNTIME / "connections.json").write_text(
            json.dumps(self.profiles, ensure_ascii=False), "utf8"
        )
        self.link = adapters.create(
            p["mode"],
            host=p["host"],
            port=p["port"],
            rec=self.rec,
            local=p["local"],
            reconnect=p["retry"],
        )
        self.link.start()
        self.connectBtn.setText("断开")
        for w in (self.ip, self.port, self.network):
            w.setEnabled(False)

    def disconnect(self):
        if self.link:
            self.link.close()
            self.link = None
        self.rec.stop()
        self.recordBtn.setText("● 录制")
        self.recordBtn.setEnabled(False)
        self.connectBtn.setText("连接飞控")
        for w in (self.ip, self.port, self.network):
            w.setEnabled(True)
        if self.s.live:
            self.online = False
            self.source.setText("○ 离线缓存")
            self.set_play(False)

    def record(self):
        if self.rec.q is not None:
            self.rec.stop()
            self.recordBtn.setText("● 录制")
            return
        path = savepath(self, time.strftime("FS_%Y%m%d_%H%M%S.csv"), "CSV (*.csv)")
        if path:
            self.rec.start(path)
            self.recordBtn.setText("■ 停止录制")

    def sim(self):
        self.disconnect()
        self.use(demo())

    def open_file(self):
        if self.busy:
            return
        f, _ = W.QFileDialog.getOpenFileName(
            self, "打开飞行日志", "", "Flight log (*.ulg *.csv)"
        )
        if f:
            self.disconnect()
            self.busy = True
            self.note("正在解析数据…")

            def loader():
                try:
                    self.jobs.put(load(f))
                except Exception as ex:
                    self.jobs.put(ex)

            threading.Thread(target=loader, daemon=True).start()

    def cache_set(self):
        v, ok = W.QInputDialog.getInt(
            self,
            "历史缓存",
            "实时保留秒数（每变量最多 300000 点）",
            self.cache,
            10,
            1800,
        )
        if ok:
            self.cache = v

    def set_play(self, run):
        self.running = run
        self.playBtn.setText("暂停" if run else "继续")
        self.changed()

    def play(self):
        if self.now >= self.s.end and not self.s.live:
            self.now = 0
        self.set_play(not self.running)
        if self.running:
            for d in self.charts:
                d.widget().follow = True

    def seek(self, x):
        self.set_play(False)
        self.now = float(np.clip(x, 0, self.s.end))
        self.changed()
        for d in self.charts:
            d.widget().follow = True

    def step(self, n):
        k = next(iter(self.selected()), "")
        t = self.s.pair(k)[0]
        j = (
            t.searchsorted(self.now, "right")
            if n > 0
            else t.searchsorted(self.now, "left") - 1
        )
        self.seek(t[j] if 0 <= j < len(t) else self.now + n * 0.01)

    def mark(self):
        when = self.now
        name, ok = W.QInputDialog.getText(self, "事件标记", f"{when:.4f} s")
        if ok:
            self.marks.append((when, name))
            self.markers.addItem(f"{when:.2f} · {name}")

    def span_value(self):
        try:
            return min(7200, max(0.05, float(self.span.currentText())))
        except ValueError:
            return 10

    def bounds(self):
        width = self.span_value()
        end = max(self.now, width)
        return end - width, end

    def interval(self):
        if self.region_value:
            return self.region_value
        return max(0, self.now - self.span_value()), self.now

    def region(self):
        s, ok = W.QInputDialog.getText(
            self,
            "分析范围",
            "统计、FFT、CSV 起止时间（秒，逗号分隔）",
            text="%.3f, %.3f" % self.interval(),
        )
        if ok:
            try:
                a, b = map(float, s.split(","))
                if not 0 <= a < b <= self.s.end + 0.001:
                    raise ValueError()
                self.region_value = (a, b)
                self.changed()
            except ValueError:
                self.note("时间范围无效")

    def unregion(self):
        self.region_value = None
        self.changed()

    def math(self):
        keys = [k for k in self.selected() if not k.startswith("math.")]
        if not 1 <= len(keys) <= 12:
            self.note("请勾选 1 至 12 个原始变量")
            return
        d = W.QDialog(self)
        d.setWindowTitle("计算曲线  /  时间对齐")
        l = vertical(d)
        name = W.QLineEdit("误差" + str(len(self.s.formulas) + 1))
        exp = W.QLineEdit("A-B" if len(keys) > 1 else "abs(A)")
        l.addWidget(
            W.QLabel("\n".join(chr(65 + i) + "    " + k for i, k in enumerate(keys)))
        )
        l.addLayout(row("名称", name))
        l.addLayout(row("公式", exp))
        l.addWidget(
            W.QLabel(
                " +  -  *  /  **  sin  cos  tan  abs  sqrt  deg  diff  integ\n mean(A, 10)  滑动平均       low(A, 30)  30 Hz 低通"
            )
        )
        l.addWidget(btn("创建曲线", d.accept))
        if d.exec():
            try:
                k = "math." + name.text().strip()
                self.s.compute(k, exp.text(), keys)
                self.tree_build()
                self.select([k])
                self.new_chart()
                self.nodes[k].parent().setExpanded(True)
                self.tree.scrollToItem(self.nodes[k])
            except Exception as ex:
                self.note(str(ex))

    def table(self, title, headers, rows):
        d = W.QDialog(self)
        d.setWindowTitle(title)
        d.resize(890, 490)
        l = vertical(d)
        w = W.QTableWidget(len(rows), len(headers))
        w.setHorizontalHeaderLabels(headers)
        for i, values in enumerate(rows):
            for j, x in enumerate(values):
                w.setItem(i, j, W.QTableWidgetItem(str(x)))
        w.setEditTriggers(W.QAbstractItemView.NoEditTriggers)
        w.resizeColumnsToContents()
        w.setSortingEnabled(True)
        l.addWidget(w)
        l.addWidget(btn("导出 CSV", lambda: self.csv(headers, rows)))
        d.exec()

    def overview(self):
        rows = []
        for t, fields in [
            ("vehicle_status", "nav_state arming_state failsafe"),
            ("battery_status", "voltage_v remaining current_a"),
            ("cpuload", "load ram_usage"),
            (ATT, "roll pitch yaw"),
            (POS, "x y z vx vy vz xy_valid z_valid"),
            ("estimator_status", "vel_test_ratio pos_test_ratio hgt_test_ratio"),
        ]:
            for f in fields.split():
                k = t + "." + f
                v = self.s.value(k, self.now)
                a = describe(k)
                rows.append(
                    [k, a[0], f"{v:.5g}" if np.isfinite(v) else "未订阅或无数据", a[1]]
                )
        self.table(
            f"飞行快照  {self.now:.4f} s", ["变量", "说明", "数值", "单位"], rows
        )

    def params(self):
        self.table("日志初始参数", ["参数", "数值"], list(self.s.params.items()))

    def statistics(self):
        rows = []
        for k in self.selected():
            t, y = self.s.observed(k, *self.interval())
            y = y[np.isfinite(y)].astype(float)
            if len(y):
                rows.append(
                    [k, len(y)]
                    + [
                        f"{x:.6g}"
                        for x in [
                            rate(t),
                            y.min(),
                            y.max(),
                            y.mean(),
                            y.std(),
                            np.sqrt(np.mean(y * y)),
                            np.ptp(y),
                        ]
                    ]
                )
        self.table(
            "选区统计   %.3f – %.3f s" % self.interval(),
            [
                "变量",
                "有效样本",
                "Hz",
                "最小",
                "最大",
                "均值",
                "标准差",
                "RMS",
                "峰峰值",
            ],
            rows,
        )

    def csv(self, head, rows):
        f = savepath(self, "export.csv", "CSV (*.csv)")
        if f:
            try:
                with open(f, "w", newline="", encoding="utf-8-sig") as file:
                    wr = csv.writer(file)
                    wr.writerow(head)
                    wr.writerows(rows)
                self.note("已导出 " + f)
            except OSError as ex:
                self.note(str(ex))

    def save_marks(self):
        self.csv(["time_s", "event"], self.marks)

    def export(self):
        data = [(k, *self.s.pair(k, *self.interval())) for k in self.selected()]
        if not data:
            self.note("请先勾选导出字段")
            return
        self.csv(
            ["timestamp_us", "key", "value"],
            (
                (int(round(t * 1e6)) + self.s.origin, k, v)
                for k, ts, ys in data
                for t, v in zip(ts, ys)
            ),
        )

    def shot(self):
        f = savepath(self, "FlightScope.png", "PNG (*.png)")
        if f:
            self.grab().save(f)

    def tick(self):
        wall = time.monotonic()
        dt = wall - self.tick_time
        self.tick_time = wall
        if not self.jobs.empty():
            data = self.jobs.get()
            self.busy = False
            self.alert.clear()
            if isinstance(data, Exception):
                self.note(str(data))
            else:
                self.disconnect()
                self.use(data)
        if self.link:
            for _ in range(12):
                try:
                    kind, v = self.link.events.get_nowait()
                except queue.Empty:
                    break
                if kind == "new":
                    if self.s.live and self.s.wire == v.wire:
                        v.formulas = self.s.formulas
                        v.catalog.update(self.s.catalog)
                        self.s = v
                        self.online = True
                        self.now = 0
                        self.set_play(True)
                        self.source.setText("● 在线  ·  已重连")
                        self.subscribe()
                    else:
                        for topic, q in [(ATT, "q"), (ATT + "_setpoint", "q_d")]:
                            if f"{topic}.{q}[0]" in v.catalog:
                                for angle in ["roll", "pitch", "yaw"]:
                                    v.catalog[topic + "." + angle] = "derived"
                        self.use(v)
                elif kind == "data":
                    append(self.s, v, self.cache)
                    self.arrival = wall
                elif kind == "down":
                    self.source.setText(
                        "○ 重连中" if self.profile["retry"] else "○ 已断开"
                    )
                    if not self.profile["retry"]:
                        self.disconnect()
                        self.note(v)
                        break
                    self.online = False
                    self.note(v)
                    if self.rec.q is not None:
                        self.record()
                else:
                    self.note(v)
        if self.rec.error:
            self.note(self.rec.error)
            self.rec.error = ""
        if self.running:
            if self.s.live:
                self.now = self.s.end
            else:
                self.now = min(
                    self.s.end, self.now + dt * float(self.speed.currentText())
                )
                if self.now >= self.s.end:
                    self.set_play(False)
        slow = wall - self.lastslow > 0.27 or self.dirty
        if slow:
            if self.s.live:
                self.s.derive()
                for k, (e, keys) in list(self.s.formulas.items()):
                    try:
                        self.s.compute(k, e, keys)
                    except Exception:
                        continue
            self.live_values()
            self.fft.refresh()
            self.lastslow = wall
        if self.dirty or self.running or slow:
            for d in self.charts:
                d.widget().update_data()
            self.flight.refresh(slow)
            self.clock.setText(f"{self.now:8.3f} / {self.s.end:.2f} s")
            if not self.slider.isSliderDown():
                self.slider.setValue(round(100000 * self.now / max(0.001, self.s.end)))
            self.dirty = False

    def live_values(self):
        if self.diag_page:
            texts = diagnostics.render(self.s, self.now, self.diag_page)
            if self.s.live and (
                not self.online or time.monotonic() - self.arrival > 2.5
            ):
                texts = ["数据已冻结", "—", "—", "—"]
            for i, (box, text) in enumerate(zip(self.readouts, texts)):
                box.setText(text)
                color = (
                    ("#43d6c0" if self.dark else "#087d72")
                    if i == 0
                    else ("#e0ecf7" if self.dark else "#16304b")
                )
                if any(
                    x in text for x in ("缺测", "干预", "冻结", "告警", "超时", "冲突")
                ):
                    color = "#d98c2d"
                box.setStyleSheet(f"font-weight:600;color:{color};padding:3px 7px")

        self.tree.blockSignals(True)
        for i in range(self.tree.topLevelItemCount()):
            p = self.tree.topLevelItem(i)
            if not p.isExpanded() or p.isHidden():
                continue
            for j in range(p.childCount()):
                it = p.child(j)
                if it.isHidden():
                    continue
                k = it.data(0, 256)
                v = self.s.value(k, self.now)
                hz = rate(self.s.pair(k)[0])
                it.setText(1, f"{v:.5g}" if np.isfinite(v) else "—")
                it.setText(2, f"{hz:.1f}" if hz else "—")
        self.tree.blockSignals(False)
        msg = (
            self.link.stats
            if self.link
            else f"{len(self.s.available)} 话题实例   ·   {len(self.s.catalog)} 字段   ·   飞控起点 {self.s.origin} µs"
        )
        if (
            self.online
            and self.link
            and self.link.want
            and time.monotonic() - self.arrival > 2.5
        ):
            msg = "⚠ 超过 2.5 秒无新数据，当前值已冻结   " + msg
        if self.region_value:
            msg += "   ·   固定选区 %.2f – %.2f s" % self.region_value
        self.status.setText("  " + msg)

    def closeEvent(self, e):
        self.disconnect()
        self.timer.stop()
        RUNTIME.mkdir(exist_ok=True)
        self.config.write_text(
            json.dumps(
                dict(favs=sorted(self.favs), dark=self.dark), ensure_ascii=False
            ),
            "utf8",
        )
        super().closeEvent(e)


def start():
    app = W.QApplication(sys.argv)
    app.setStyle("Fusion")
    pg.setConfigOptions(antialias=False)
    if "--self-test" in sys.argv:
        main = Main()
        main.flight.scene.model(str(ROOT / "assets" / "HYSONIX_X.glb"))
        main.apply_template("高度目标与保护")
        assert len(main.forms) >= 18 and len(main.charts) == 3
        dlg = Connections(main, RUNTIME)
        Path(sys.argv[-1]).write_text(
            "PASS 18 templates / GLB / connections / demo", "utf8"
        )
        return
    if "--view-test" in sys.argv:
        from view_check import exercise

        return exercise(app, Main(), Path(sys.argv[-1]))
    from runtime_watch import watch_ui

    with watch_ui(RUNTIME, app):
        main = Main(load(sys.argv[1]) if len(sys.argv) > 1 else None)
        main.showMaximized()
        sys.exit(app.exec())


if __name__ == "__main__":
    start()

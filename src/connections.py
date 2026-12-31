"""Local connection presets and non-blocking, user-initiated board identification."""

import json, socket, queue, threading, time, ipaddress
from PySide6 import QtCore as C, QtWidgets as W, QtNetwork as N
from adapters import registry
from link import connection_hint


def profiles(root):
    sim = dict(local="", host="127.0.0.1", port=14660, mode="TCP", retry=True)
    try:
        data = json.loads((root / "connections.json").read_text("utf8"))
        for v in data["items"].values():
            if v["mode"] not in registry or not all(
                k in v for k in ("local", "host", "port", "retry")
            ):
                raise ValueError()
        if data["last"] in data["items"]:
            data["items"].setdefault("本地仿真 SITL", sim)
            return data
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return {
        "last": "默认",
        "items": {
            "本地仿真 SITL": sim,
            "默认": dict(
                local="",
                host="192.168.144.211",
                port=14660,
                mode="TCP + UDP",
                retry=True,
            ),
        },
    }


def probe(search, host, local, port, result):
    try:
        if not search:
            with socket.create_connection(
                (str(ipaddress.IPv4Address(host)), port), 2, source_address=(local, 0)
            ) as c:
                with c.makefile("rb") as f:
                    if f.readline(16) != b"FS1\n":
                        raise ValueError("非 FlightScope 服务")
            result.put(("TCP 目录握手正常，UDP 请连接后查看速率", []))
            return
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            u.bind((local, 0))
            u.settimeout(0.15)
            u.sendto(b"FS_DISCOVER\n", ("255.255.255.255", port))
            end = time.monotonic() + 1.5
            found = set()
            while time.monotonic() < end:
                try:
                    reply, (ip, p) = u.recvfrom(100)
                    if reply == b"FS1 HYSONIX\n" and p == port:
                        found.add(ip)
                except socket.timeout:
                    pass
            result.put(
                (
                    f"识别到 {len(found)} 台。需板端开启 discovery 并允许本机。已知 IP 可直接连接。",
                    sorted(found),
                )
            )
    except Exception as e:
        result.put((str(e) if search else connection_hint(e, host, port), []))


class Connections(W.QDialog):
    def __init__(self, main, root):
        super().__init__(main)
        self.setWindowTitle("连接设置 · 有线网络 / WiFi")
        self.setMinimumWidth(520)
        form = W.QFormLayout(self)
        self.root = root
        self.data = profiles(root)
        self.q = queue.Queue()
        self.name = W.QComboBox()
        self.name.setEditable(True)
        self.name.addItems(self.data["items"])
        self.name.setCurrentText(self.data["last"])
        self.local = W.QComboBox()
        self.local.addItem("自动选择路由", "")
        for nic in N.QNetworkInterface.allInterfaces():
            for a in nic.addressEntries():
                if (
                    a.ip().protocol()
                    == N.QAbstractSocket.NetworkLayerProtocol.IPv4Protocol
                ):
                    ip = a.ip().toString()
                    self.local.addItem(f"{nic.humanReadableName()}   {ip}", ip)
        self.mode = W.QComboBox()
        self.mode.addItems(registry)
        self.host = W.QComboBox()
        self.host.setEditable(True)
        self.port = W.QSpinBox()
        self.port.setRange(1024, 65535)
        self.retry = W.QCheckBox("断开后每 2 秒重试")
        for title, w in [
            ("配置名（改名另存）", self.name),
            ("本地网卡", self.local),
            ("板卡 IPv4", self.host),
            ("服务端口", self.port),
            ("传输方式", self.mode),
            ("", self.retry),
        ]:
            form.addRow(title, w)
        self.load(self.data["last"])
        self.host.setCurrentText(main.ip.text())
        self.port.setValue(main.port.value())
        self.name.textActivated.connect(
            lambda name: self.load(name) if name in self.data["items"] else None
        )
        self.info = W.QLabel(
            "已知板卡 IP 可直接连接。手动指定电脑 IP 启动时不响应设备发现，仍可测试连接。"
        )
        self.info.setWordWrap(True)
        form.addRow(self.info)
        box = W.QHBoxLayout()
        for label, fn in [
            ("识别设备", lambda: self.run(True)),
            ("测试连接", lambda: self.run(False)),
            ("删除配置", self.remove),
            ("保存并使用", self.save),
            ("取消", self.reject),
        ]:
            w = W.QPushButton(label)
            box.addWidget(w)
            w.clicked.connect(fn)
        form.addRow(box)
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(150)

    def load(self, name):
        v = self.data["items"][name]
        self.host.setCurrentText(v["host"])
        self.port.setValue(v["port"])
        self.mode.setCurrentText(v["mode"])
        self.retry.setChecked(v["retry"])
        idx = self.local.findData(v["local"])
        if idx < 0:
            self.local.addItem("不可用  " + v["local"], v["local"])
            idx = self.local.count() - 1
        self.local.setCurrentIndex(idx)

    def remove(self):
        name = self.name.currentText()
        if len(self.data["items"]) > 1 and name in self.data["items"]:
            del self.data["items"][name]
            self.name.removeItem(self.name.findText(name))
            self.name.setCurrentIndex(0)
            self.load(self.name.currentText())
            self.info.setText("保存后删除生效")

    def run(self, search):
        self.info.setText("正在检查…")
        threading.Thread(
            target=probe,
            args=(
                search,
                self.host.currentText(),
                self.local.currentData(),
                self.port.value(),
                self.q,
            ),
            daemon=True,
        ).start()

    def poll(self):
        if self.q.empty():
            return
        text, ips = self.q.get()
        self.info.setText(text)
        old = self.host.currentText()
        self.host.clear()
        self.host.addItems(ips)
        self.host.setCurrentText(old)

    def save(self):
        name = self.name.currentText().strip()
        try:
            ip = str(ipaddress.IPv4Address(self.host.currentText().strip()))
        except ValueError:
            self.info.setText("请填写有效 IPv4")
            return
        if not name:
            self.info.setText("请填写配置名")
            return
        self.data["last"] = name
        self.data["items"][name] = dict(
            host=ip,
            port=self.port.value(),
            local=self.local.currentData(),
            mode=self.mode.currentText(),
            retry=self.retry.isChecked(),
        )
        (self.root / "connections.json").write_text(
            json.dumps(self.data, ensure_ascii=False), "utf8"
        )
        self.accept()

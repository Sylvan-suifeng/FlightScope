import os, sys, tempfile, glob, json, time
from pathlib import Path

os.environ["FLIGHTSCOPE_HOME"] = tempfile.mkdtemp(prefix="flightscope-test-")
import atexit, shutil

atexit.register(shutil.rmtree, os.environ["FLIGHTSCOPE_HOME"], ignore_errors=True)
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from mock_board import Board
from main import *
from scene import stock
from data import spectrum, calculate
from link import parse_catalog
from scipy.spatial.transform import Rotation

(ROOT / "test-output").mkdir(exist_ok=True)
app = W.QApplication([])
app.setStyle("Fusion")
if os.name == "nt":
    for f in ["msyh.ttc", "msyhbd.ttc", "arial.ttf", "segoeui.ttf", "seguisym.ttf"]:
        G.QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)
    app.setFont(G.QFont("Microsoft YaHei UI", 9))
m = Main()
m.timer.stop()
m.resize(1520, 940)
m.show()


def cycle(count=2):
    for _ in range(count):
        app.processEvents()
        m.tick()


def wait_for(fn, seconds=6):
    start = time.monotonic()
    while not fn():
        cycle(1)
        time.sleep(0.015)
        if time.monotonic() - start > seconds:
            raise RuntimeError("timeout " + m.status.text() + " " + m.alert.text())


cycle()
m.seek(8)
cycle()
assert len(m.charts) == 3
m.grab().save(str(ROOT / "test-output" / "模拟飞行.png"))
s = m.s
k = "sensor_gyro.x"
f, y, *_ = spectrum(s.pair(k), 4096, "hann", False)
assert abs(f[y.argmax()] - 0.26) < 0.1  # roll input, ~0.263 Hz
band = f > 20
assert abs(f[band][y[band].argmax()] - 83) < 0.2
assert abs(f[f > 120][y[f > 120].argmax()] - 164) < 0.2
t = np.arange(10.0)
assert np.allclose(calculate("sqrt(A**2 + B**2)", t, {"A": 3 * t, "B": 4 * t}), 5 * t)
for expr in ["__import__('os')", "A.__dict__", "open('x')"]:
    try:
        calculate(expr, t, {"A": t})
    except ValueError:
        continue
    raise AssertionError(expr)
s.compute("math.error", "A-B", [SP + ".roll", RATE + ".xyz[0]"])
print("demo, FFT motion peak, 83/164 Hz, math OK", f[y.argmax()])
m.flight.scene.model(str(ROOT / "assets" / "HYSONIX_X.glb"))
m.flight.toggle()
m.flight.camera_buttons["全景"].click()
assert m.flight.scene.camera == "全景"
cycle()
m.select([k, "sensor_gyro#1.x"])
m.toggle_fft()
for i in range(4):
    m.fft.type.setCurrentIndex(i)
    cycle()
    m.fft.refresh()
    assert len(m.fft.output) > 0
    if i == 2:
        m.grab().save(str(ROOT / "test-output" / "时频分析.png"))
m.toggle_fft()
m.flight.toggle()
m.switch()
cycle()
m.switch()
m.flight.camera_buttons["跟随"].click()
assert m.flight.scene.camera == "跟随"
for name in list(m.forms):
    m.apply_template(name)
    cycle()
    assert m.charts
m.fftDock.hide()
for view in diagnostics.PAGES:
    m.apply_template(view)
    m.seek(13)
    cycle()
    assert len(m.charts) == 3 and m.diagbar.isVisible()
    assert all(box.text() != "—" for box in m.readouts)
    if view == "高度目标与保护":
        assert "缺测" in m.readouts[1].text() and "缺测" in m.readouts[3].text()
    m.grab().save(str(ROOT / "test-output" / (view + ".png")))
m.apply_template("角速度环")
m.templates.setCurrentText("角速度环")
assert (
    np.isnan(s.value("height_reference_status.agl", 13))
    and s.value("height_reference_status.work_rel", 13) < 0
)
print(len(m.forms), "templates, height validity, GLB, spectra, theme OK")
if len(sys.argv) > 1:
    for path in sys.argv[1:]:
        m.use(load(path))
        m.seek(83.95)
        cycle()
        it = m.s
        print(
            Path(path).name,
            "topics",
            len(it.available),
            "fields",
            len(it.catalog),
            "duration",
            it.end,
            "params",
            len(it.params),
        )
        if "log_6_" in path:
            assert abs(it.value(RATE + ".xyz[0]", 83.95) + 0.8466463) < 1e-4
            m.grab().save(str(ROOT / "test-output" / "日志回放.png"))
            for name in list(m.forms):
                m.apply_template(name)
                cycle()
            m.fftDock.hide()
board = Board(0)
board.start()
m.ip.setText("127.0.0.1")
m.port.setValue(board.port)
m.connect_board()
wait_for(lambda: m.s.live and m.s.end > 0.45)
m.apply_template("高度与有效性")
wait_for(
    lambda: "height_reference_status.valid" in board.wanted
    and m.s.value("height_reference_status.agl", m.now) > 0
)
assert (
    board.wanted["height_reference_status.valid"]
    == board.wanted["height_reference_status.agl"]
)
m.apply_template("角速度环")
m.select([k])
m.hz.setValue(200)
m.batch()
wait_for(lambda: board.wanted.get(k) == 200 and len(m.s.pair(k)[0]) > 50)
with tempfile.TemporaryDirectory(dir=ROOT / "test-output") as tmp:
    path = Path(tmp) / "record.csv"
    m.rec.start(path)
    recorded_at = m.s.end
    wait_for(lambda: m.s.end > recorded_at + 0.7)
    m.rec.stop()
    assert len(load(path).pair(k)[0]) > 20
m.set_play(False)
ts = m.now
wait_for(lambda: m.s.end > ts + 0.25)
assert m.now == ts
assert abs(rate(m.s.pair(k)[0]) - 200) < 1
print("TCP + UDP local, rate change, capture/reload, pause OK", m.link.stats)
m.disconnect()
m.profile["mode"] = "TCP"
m.connect_board()
wait_for(lambda: m.online and m.link.metrics and m.link.metrics["received"] > 2)
print("TCP only", m.link.metrics)
m.disconnect()
board.stop = True
board.join(1)
m.hide()
print("PASS")

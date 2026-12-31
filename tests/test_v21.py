"""Qt interaction, demand, task recovery and report integration. No hardware."""

from pathlib import Path
import tempfile, sys, os, time, shutil, atexit, json

root = Path(tempfile.mkdtemp(prefix="scope21"))
atexit.register(shutil.rmtree, root, ignore_errors=True)
os.environ.update(FLIGHTSCOPE_HOME=str(root), QT_QPA_PLATFORM="offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from main import Main, W, C, append
from tasks import ARM, LAND, FIX, LAT, LON, MODE, read_project
from openpyxl import load_workbook
from report import workbook
from data import Source

app = W.QApplication([])
m = Main()
m.timer.stop()
m.show()


def run():
    app.processEvents()
    m.tick()
    app.processEvents()


run()
first = m.focus_plot
keep = first.keys()
m.new_chart()
run()
assert m.focus_plot is not first and not m.selected()
k = "sensor_gyro.x"
m.nodes[k].setCheckState(0, C.Qt.Checked)
run()
assert m.focus_plot.keys() == [k] and first.keys() == keep
m.locate(6.5, True)
run()
text = m.focus_plot.info.text()
assert m.locked and not m.running and m.now == 6.5
m.focus_plot.update_data()
assert text == m.focus_plot.info.text()
m.release()
m.flight.camera_buttons["俯视"].click()
m.fps.setCurrentText("60")
m.set_rate(k, 180)
m.toggle_status()
m.status_keys = [ARM, MODE]
layout = m.snapshot()
m.restore(json.loads(json.dumps(layout)))
run()
assert (
    m.focus_plot.keys() == [k]
    and m.flight.scene.camera == "俯视"
    and m.requests[k] == 180
)
assert m.status_keys == [ARM, MODE] and not m.status_dock.isHidden()
m.status_dock.hide()
m.flightDock.hide()
m.fftDock.hide()
for d in m.charts:
    d.hide()
run()
m.subscribe()
assert not m.requests, m.requests
m.apply_template("角速度环")
run()
m.seek(5)
m.start_task()
m.seek(6)
run()
m.mark()
m.events[-1]["name"] = "=1+2"
m.seek(7)
run()
m.finish_task()
m.writer.submit(lambda: None).result(timeout=10)
doc, s = read_project(m.task_path)
assert (
    s.end >= 6.9 and len(s.series) > 4 and doc["complete"] and len(doc["events"]) >= 3
)
assert not doc["info"].get("纬度")
doc["params"] = {"开始": {"FOO": "1"}, "结束": {"FOO": "2"}}
doc["info"]["任务名称"] = "模拟测试"
x = root / "export.xlsx"
workbook(doc, m.task_path, x)
wb = load_workbook(x)
assert wb.active.page_setup.fitToWidth == wb.active.page_setup.fitToHeight == 1
assert (
    "L$23" in str(wb.active.print_area) and str(wb.active.page_setup.paperSize) == "9"
)
assert wb["任务参数"]["D2"].value == "变化" and wb["状态历史"].max_row > 1
assert any(c.value == "=1+2" and c.data_type == "s" for c in wb["事件明细"]["C"])
assert wb["字段统计"].max_row > 2
if len(sys.argv) > 1:
    shutil.copyfile(x, sys.argv[1])
print("PASS active chart, lock, templates, zero demand, recording, A4 XLSX, recovery")
u = Source("mock")
u.wire = {k: "0:0:0" for k in [ARM, LAND, MODE, FIX, LAT, LON]}
u.catalog.update(dict.fromkeys(u.wire, "float"))
u.live = True
m.use(u)
m.auto_task.setChecked(True)


def sample(sec, armed, land, lat=30.1234):
    rows = [
        (int(1000000 + sec * 1000000), k, v)
        for k, v in [
            (ARM, armed),
            (MODE, 2),
            (LAND, land),
            (FIX, 3),
            (LAT, lat),
            (LON, 104.54321),
        ]
    ]
    append(u, rows, 300)
    m.consume(rows)
    run()


sample(0, 1, 1)
sample(1, 2, 1)
assert m.recording and m.info["纬度"] == "30.1234000"
sample(2, 2, 0, 31)
sample(3, 2, 1)
sample(4, 1, 1)
assert (
    not m.recording and len(m.doc["sorties"]) == 1 and m.doc["sorties"][0]["land"] == 3
)
assert m.info["纬度"] == "30.1234000"
m.auto_task.setChecked(False)
m.start_task()
m.manual_location = True
m.info["纬度"] = "manual"
for n in [5, 10]:
    sample(n, 2, 1)
    sample(n + 1, 2, 0)
    sample(n + 2, 2, 1)
    sample(n + 3, 1, 1)
assert len(m.doc["sorties"]) == 2 and m.info["纬度"] == "manual"
m.finish_task()
m.close()
print("PASS automatic & manual tasks, takeoff/landing, GPS freeze and manual override")

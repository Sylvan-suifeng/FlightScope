"""Qt gestures, offline event persistence, real ULog metadata, scoped XLSX."""
from pathlib import Path
import sys,os,tempfile,csv,json,time,hashlib,atexit,shutil
root=Path(tempfile.mkdtemp(prefix="fs23-"))
atexit.register(shutil.rmtree,root,ignore_errors=True)
os.environ.update(QT_QPA_PLATFORM="offscreen",FLIGHTSCOPE_HOME=str(root))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from main import Main,W,C,G,load,np
from PySide6.QtTest import QTest
from openpyxl import load_workbook
from report import workbook
from tasks import MODE,ARM,LAND,FAIL,LAT,LON,FIX
Qt=C.Qt
app=W.QApplication([])
m=Main()
m.timer.stop()
m.resize(1580,980)
m.show()
m.flightDock.hide()
m.fftDock.hide()
def run(n=2):
    for _ in range(n):
        app.processEvents()
        m.tick()
        app.processEvents()
def point(g,idx):
    return g.p.mapFromScene(g.legend.items[idx][1].sceneBoundingRect().center())
def press(g,p,button=Qt.LeftButton):
    QTest.mousePress(g.p.viewport(),button,Qt.NoModifier,p)
def drag(g,p,q,button=Qt.LeftButton):
    press(g,p,button)
    QTest.mouseMove(g.p.viewport(),q)
    QTest.mouseRelease(g.p.viewport(),button,Qt.NoModifier,q)
    run()
m.seek(10)
run()
g=m.focus_plot
k1,k2="sensor_gyro.x","sensor_gyro.y"
m.select([k1,k2])
run()
assert g.vb.sceneBoundingRect().contains(g.p.mapToScene(point(g,0)))
QTest.mouseClick(g.p.viewport(),Qt.LeftButton,Qt.NoModifier,point(g,0))
run()
assert not g.series[0][1].isVisible() and len(g.legend.items)==2
assert k1 in m.requests
m.stop_hidden.setChecked(True)
assert k1 not in m.requests
QTest.mouseDClick(g.p.viewport(),Qt.LeftButton,Qt.NoModifier,point(g,1))
run()
assert g.visibility()=={k1:False,k2:True}
g.toggle_curve(1,True)
g.toggle_curve(0)
assert g.visibility()=={k1:True,k2:True}
g.toggle_curve(1,True)
assert g.visibility()=={k1:False,k2:True}
g.toggle_curve(1,True)
assert g.visibility()=={k1:True,k2:True}
peer=m.charts[1].widget()
other=m.charts[2].widget()
other.sync_btn.setChecked(False)
prior=other.vb.viewRange()[0]
old=other.cursor.value()
p=g.p.mapFromScene(g.vb.sceneBoundingRect().center())
drag(g,p,p+C.QPoint(60,5))
assert m.locked and not m.running and 4<m.now<9 and peer.cursor.value()==m.now and other.cursor.value()==old
locked=m.now
QTest.mouseMove(g.p.viewport(),p)
run()
assert m.now==locked and g.cursor.value()==locked
drag(g,p,p+C.QPoint(70,10),Qt.MiddleButton)
assert g.vb.viewRange()[0][0]<0
assert np.allclose(peer.vb.viewRange()[0],g.vb.viewRange()[0]) and np.allclose(other.vb.viewRange()[0],prior)
def wheel(mod):
    e=G.QWheelEvent(C.QPointF(p),C.QPointF(g.p.viewport().mapToGlobal(p)),C.QPoint(),
        C.QPoint(0,120),Qt.NoButton,mod,Qt.ScrollUpdate,False)
    app.sendEvent(g.p.viewport(),e)
    run()
r=np.ptp(g.vb.viewRange(),axis=1)
wheel(Qt.ControlModifier)
r2=np.ptp(g.vb.viewRange(),axis=1)
assert r2[0]<r[0] and np.isclose(r2[1],r[1])
wheel(Qt.ShiftModifier)
r3=np.ptp(g.vb.viewRange(),axis=1)
assert np.isclose(r3[0],r2[0]) and r3[1]<r2[1]
g.mark()
run()
a,b=m.interval()
assert g.measure()==peer.measure() and not other.measure()
px=g.p.mapFromScene(g.vb.mapViewToScene(C.QPointF(a,0)))
drag(g,C.QPoint(px.x(),p.y()),C.QPoint(px.x()+32,p.y()))
assert m.interval()[0]>a and peer.measure()==m.interval()
for row in m.measurement_rows():
    t,y=m.s.observed(row[0],*m.interval())
    assert np.isclose(float(row[-2]),np.sqrt(np.mean(y*y)),rtol=1e-5)
g.spec["curves"][0]["width"]=3.5
g.toggle_curve(1)
layout=json.loads(json.dumps(m.snapshot()))
m.restore(layout)
run()
g=m.focus_plot
assert not m.charts[2].widget().linked and g.spec["curves"][0]["width"]==3.5
assert not g.visibility()[k2] and m.stop_hidden.isChecked()
assert np.allclose(np.ptp(g.vb.viewRange(),axis=1),r3)
m.fftDock.show()
run()
m.fft.refresh()
assert len(m.fft.series)==2
m.fft.toggle_curve(0)
assert not m.fft.series[0][1].isVisible()
m.fftDock.hide()
print("PASS Qt legend, visibility, subscriptions, cursor, hover, middle pan, wheel, sync, A/B, RMS, template, FFT")
path=root/"flight.csv"
with path.open("w",newline="") as f:
    w=csv.writer(f)
    w.writerow(["timestamp_us","key","value"])
    for j in range(101):
        for k,v in {ARM:2 if 10<=j<95 else 1,LAND:int(not 20<=j<80),MODE:2 if j<48 else 14,
                FAIL:int(41<=j<=43),LAT:30.3,LON:104.,FIX:3,**{"vehicle_local_position."+key:v for key,v in
                dict(x=j/10,y=0,z=-j/10,vx=1,vy=0,vz=0,z_valid=1,xy_valid=1,v_xy_valid=1,v_z_valid=1,
                     xy_reset_counter=0,z_reset_counter=0).items()}}.items():
            w.writerow([1000000+j*100000,k,v])
original=path.read_bytes()
m.use(load(path))
run()
assert m.info["经度"]=="104.0000000" and len(m.s.review["sorties"])==1
assert any(e["name"]=="起飞" for e in m.events)
m.jump_event(4.2)
m.mark()
m.events[-1]["name"]="=观察 A"
m.save_task()
m.writer.submit(lambda:None).result()
m.use(load(path))
m.jump_event(4.2)
run()
assert path.read_bytes()==original and m.events[-1]["name"]=="=观察 A"
doc=m.review_document()
for sel in (None,(3.,5.)):
    out=root/"report.xlsx"
    workbook(doc,None,out,source=m.s,selection=sel)
    wb=load_workbook(out)
    assert wb.active["C12"].value==("2.0 s" if sel else "6.0 s")
    assert wb["事件明细"].page_setup.fitToWidth==1
    assert any(c.value=="=观察 A" and c.data_type=="s" for c in wb["事件明细"]["C"])
    if sel:
        assert all(3<=c.value<=5 for c in list(wb["事件明细"]["A"])[1:])
        assert np.isclose(dict(list(wb["飞行统计"].values)[1:])["空中水平轨迹长度 m"],2)
    wb.close()
print("PASS persisted events, GPS, sorties, range clipping, flight statistics, A4, formula-safe event")
# Exercise actual dialog callbacks, not just the workbook function.
from unittest.mock import patch
m.focus_plot.show_range((3.,5.))
with patch.object(W.QInputDialog,"getItem",return_value=("当前选区",True)), \
     patch.object(W.QFileDialog,"getSaveFileName",return_value=(str(root/"selected.xlsx"),"Excel")):
    m.export_task()
m.writer.submit(lambda:None).result(timeout=30)
run()
assert (root/"selected.xlsx").exists(), m.alert.text()
wb=load_workbook(root/"selected.xlsx")
assert wb.active["C12"].value=="2.0 s"
wb.close()
def remove():
    dialog=app.activeModalWidget()
    table=dialog.findChild(W.QTableWidget)
    row=next(i for i in range(table.rowCount()) if table.item(i,1).text()=="人工")
    table.setCurrentCell(row,2)
    for text in ("删除选中人工事件","保存"):
        next(btn for btn in dialog.findChildren(W.QPushButton) if btn.text()==text).click()
C.QTimer.singleShot(50,remove)
m.edit_events()
m.writer.submit(lambda:None).result(timeout=10)
m.use(load(path))
run()
assert not any(e["kind"]=="人工" for e in m.events)
assert path.read_bytes()==original
print("PASS dialog export and manual deletion after reload")


if len(sys.argv)>1:
    m.use(load(sys.argv[1]))
    run()
    print("ULog events",len(m.events),"warnings",sum(e["kind"]=="报警" for e in m.events))
    workbook(m.review_document(),None,root/"real.xlsx",source=m.s)
    wb=load_workbook(root/"real.xlsx",read_only=True)
    assert wb["事件明细"].max_row==len(m.events)+1
    print("PASS real ULog",wb["字段统计"].max_row,wb["状态历史"].max_row)
    wb.close()
m.close()

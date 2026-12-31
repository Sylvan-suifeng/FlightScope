"""Viewport gestures shared by time and frequency plots."""
import time
import numpy as np
from PySide6 import QtWidgets as W, QtCore as C, QtGui as G
import pyqtgraph as pg

Qt = C.Qt
Event = C.QEvent


class Gestures:
    def gestures(self, frequency=False):
        self.frequency = frequency
        self.drag = None
        self.solo = self.before_click = None
        self.vb = self.p.getViewBox()
        self.p.viewport().installEventFilter(self)
        self.p.setContextMenuPolicy(Qt.NoContextMenu)
        self.p.getPlotItem().hideButtons()

    def legend_hit(self, pos):
        for idx,(sample,label) in enumerate(self.legend.items):
            if idx >= len(self.series):
                break
            if sample.sceneBoundingRect().united(label.sceneBoundingRect()).contains(pos):
                return idx

    def visibility(self):
        return {c["key"]:c["show"] for c,_ in self.series}

    def toggle_curve(self, i, double=False):
        c = self.series[i][0]
        key = c["key"]
        now = time.monotonic()
        if double:
            snapshot,solo = self.visibility(),self.solo
            # Qt sends a single click before its double-click event.
            if self.before_click:
                when,clicked,old,previous = self.before_click
                if clicked==key and now-when <= W.QApplication.doubleClickInterval()/1000+.15:
                    snapshot,solo = old,previous
            if solo and solo[0]==key:
                for spec,_ in self.series:
                    spec["show"] = solo[1].get(spec["key"],True)
                self.solo = None
            else:
                self.solo = key,snapshot
                for spec,_ in self.series:
                    spec["show"] = spec["key"]==key
            self.before_click = None
        else:
            self.before_click = now,key,self.visibility(),self.solo
            self.solo = None
            c["show"] = not c["show"]
        self.apply_visibility()
        self.m.subscribe()
        self.m.changed()

    def apply_visibility(self):
        for i,(spec,line) in enumerate(self.series):
            shown = spec["show"]
            line.setVisible(shown)
            if i < len(self.legend.items):
                for item in self.legend.items[i]:
                    item.setOpacity(1. if shown else .4)
            if i < len(getattr(self,"overlay",())):
                self.overlay[i].setVisible(shown)
        self.drawn = None
        if self.vb.autoRangeEnabled()[1]:
            self.vb.updateAutoRange()

    def curve_menu(self, idx, point):
        spec,line = self.series[idx]
        menu = W.QMenu(self)
        toggle = menu.addAction("隐藏" if spec["show"] else "显示")
        rename = menu.addAction("重命名…")
        color = menu.addAction("颜色…")
        width = menu.addAction("线宽…")
        delete = menu.addAction("移除曲线")
        action = menu.exec(point)
        if not action:
            return
        if action is toggle:
            return self.toggle_curve(idx)
        if action is delete:
            if self.frequency:
                self.excluded.add(spec["key"])
                self.styles.pop(spec["key"],None)
            else:
                self.spec["curves"].remove(spec)
        elif action is rename:
            text,ok = W.QInputDialog.getText(self,"曲线名称","名称",text=spec["alias"])
            if not ok or not text.strip():
                return
            spec["alias"] = text.strip()
        elif action is color:
            value = W.QColorDialog.getColor(G.QColor(spec["color"]),self)
            if not value.isValid():
                return
            spec["color"] = value.name()
        elif action is width:
            value,ok = W.QInputDialog.getDouble(self,"曲线线宽","像素",spec.get("width",1.),.5,8.,1)
            if not ok:
                return
            spec["width"] = value
        if self.frequency:
            self.reset_probe()
        else:
            self.rebuild()
            self.m.activate(self,True)
        self.m.subscribe()
        self.m.changed()

    def context_plot(self, point):
        menu = W.QMenu(self)
        menu.addAction("恢复自动范围",self.reset)
        if self.frequency:
            menu.addAction("解除频率锁定",self.reset_probe)
            menu.addAction("恢复移除的频谱曲线",self.restore_curves)
        else:
            menu.addAction("图表设置…",self.edit)
            sync = menu.addAction("同步时间与游标")
            sync.setCheckable(True)
            sync.setChecked(self.linked)
            sync.toggled.connect(self.sync_btn.setChecked)
            menu.addAction("双游标 A / B",self.mark)
            menu.addAction("区间统计",self.m.statistics)
            menu.addAction("此时刻记录事件",lambda:self.m.mark_at(self.cursor.value()))
        menu.exec(point)

    def adjust(self, x, y):
        self.vb.setRange(xRange=x,yRange=y,padding=0,disableAutoRange=True)
        if not self.frequency:
            self.follow = False
            if self.linked:
                self.m.set_play(False)
                for d in self.m.charts:
                    peer = d.widget()
                    if peer is not self and peer.linked:
                        peer.set_window(*x)
            self.m.changed()
        else:
            self.manual_view = True

    def point_at(self,pos):
        pt = self.vb.mapSceneToView(pos)
        if self.frequency:
            self.frozen = False
            self.inspect(pos)
            self.frozen = True
            return
        x = float(np.clip(pt.x(),self.m.start_time(),self.m.s.end))
        if self.drag in (0,1):
            other = self.lines[1-self.drag].value()
            x = min(x,other) if self.drag==0 else max(x,other)
            self.lines[self.drag].setValue(x)
            self.publish_range()
        elif self.linked:
            self.m.locate(x,True)
        else:
            self.private_x = x
            self.cursor.setValue(x)
            self.readout(x)
            self.m.changed()

    def gesture(self,obj,e):
        kind = e.type()
        if kind not in (Event.MouseButtonPress,Event.MouseButtonDblClick,
                         Event.MouseMove,Event.MouseButtonRelease,Event.Wheel):
            return False
        if kind==Event.MouseButtonRelease and self.drag is not None:
            self.drag = None
            self.p.setCursor(Qt.CrossCursor)
            return True
        if kind==Event.MouseMove and self.drag is None:
            return False
        pos = self.p.mapToScene(e.position().toPoint())
        box = self.vb.sceneBoundingRect()
        if kind==Event.MouseMove:
            if self.drag=="pan":
                start,x,y,w,h = self.pan
                offset = pos-start
                self.adjust(x-offset.x()*np.ptp(x)/w,y+offset.y()*np.ptp(y)/h)
            elif self.drag!="skip":
                self.point_at(pos)
            return True
        if kind==Event.Wheel:
            if not box.contains(pos):
                return False
            steps = e.angleDelta().y() or e.angleDelta().x()
            scale = 0.82**np.clip(steps/120.,-6,6)
            pt = self.vb.mapSceneToView(pos)
            x,y = np.array(self.vb.viewRange())
            if not e.modifiers() & Qt.ShiftModifier:
                x = pt.x()+(x-pt.x())*scale
            if not e.modifiers() & Qt.ControlModifier:
                y = pt.y()+(y-pt.y())*scale
            if np.ptp(x)>1e-7 and np.ptp(y)>1e-10:
                self.adjust(x,None if e.modifiers() & Qt.ControlModifier else y)
            return True
        if kind not in (Event.MouseButtonPress,Event.MouseButtonDblClick):
            return False
        if not self.frequency:
            self.m.activate(self)
        dbl = kind==Event.MouseButtonDblClick
        button = e.button()
        idx = self.legend_hit(pos)
        if idx is not None and button in (Qt.LeftButton,Qt.RightButton):
            if button==Qt.LeftButton:
                self.drag = "skip"
                self.toggle_curve(idx,dbl)
            else:
                self.curve_menu(idx,e.globalPosition().toPoint())
            return True
        if not box.contains(pos):
            return False
        if button==Qt.MiddleButton:
            if dbl:
                self.reset()
            else:
                x,y = np.array(self.vb.viewRange())
                self.pan = pos,x,y,max(1,box.width()),max(1,box.height())
                self.drag = "pan"
                self.p.setCursor(Qt.ClosedHandCursor)
        elif button==Qt.LeftButton:
            self.drag = "probe"
            if not self.frequency:
                for i,line in enumerate(self.lines):
                    if line.isVisible() and abs(self.vb.mapViewToScene(C.QPointF(line.value(),0)).x()-pos.x())<7:
                        self.drag = i
                        break
                if self.drag=="probe" and self.m.show_events.isChecked() and pos.y()<box.top()+18:
                    for event in self.shown_events:
                        if abs(self.vb.mapViewToScene(C.QPointF(event["t"],0)).x()-pos.x())<7:
                            self.drag = "skip"
                            self.m.jump_event(event["t"])
                            return True
            self.point_at(pos)
        elif button==Qt.RightButton:
            self.context_plot(e.globalPosition().toPoint())
        else:
            return False
        return True


class Timeline(Gestures):
    @property
    def linked(self):
        return self.spec.get("sync",True)

    def peers(self):
        return [d.widget() for d in self.m.charts if d.widget() is self or
                (self.linked and d.widget().linked)]

    def set_sync(self,on):
        self.spec["sync"] = on
        self.private_x = None if on else self.cursor.value()
        if on:
            peer = next((g for g in self.peers() if g is not self),None)
            if peer:
                self.follow = peer.follow
                if not self.follow:
                    self.set_window(*peer.vb.viewRange()[0])
                self.show_range(peer.measure())
        else:
            self.follow = False
        self.m.changed()

    def set_window(self,a,b):
        self.follow = False
        self.vb.setXRange(a,b,padding=0)
        self.drawn = None

    def settings(self):
        spec = self.spec.copy()
        x,y = self.vb.viewRange()
        spec["xrange"] = None if self.follow else x
        spec["yrange"] = None if self.vb.autoRangeEnabled()[1] else y
        return spec

    def measure(self):
        if self.lines[0].isVisible():
            return tuple(sorted(line.value() for line in self.lines))

    def show_range(self,span):
        for i,line in enumerate(self.lines):
            if span:
                line.setValue(span[i])
            line.setVisible(bool(span))

    def publish_range(self):
        span = self.measure()
        self.m.region_value = None
        for g in self.peers():
            if g is not self:
                g.show_range(span)
        self.m.changed()

    def mark(self):
        a,b = self.vb.viewRange()[0]
        a,b = max(a,self.m.start_time()),min(b,self.m.s.end)
        if self.measure():
            self.show_range(None)
        elif b>a:
            self.show_range((a+.25*(b-a),a+.75*(b-a)))
            if self.linked:
                self.m.set_play(False)
                for g in self.peers():
                    g.follow = False
        self.publish_range()

    def reset(self):
        if self.linked:
            self.m.release()
        self.private_x = None
        for g in self.peers():
            g.follow = True
            g.drawn = None
        self.vb.enableAutoRange(axis="y")
        self.m.changed()

    def plot_events(self,lo,hi):
        key = self.m.event_revision,lo,hi,self.m.show_events.isChecked()
        if key == self.event_key:
            return
        self.event_key = key
        self.shown_events = []
        if self.m.show_events.isChecked():
            self.shown_events = [e for e in self.m.events if lo<=e["t"]<=hi]
        # Reuse lines while scrolling. The event list retains even dense bursts.
        events = self.shown_events
        if len(events)>40:
            events = sorted(events,key=lambda e:not e["key"])[:40]
        if bool(events)!=getattr(self,"has_flags",False):
            self.has_flags = bool(events)
            self.legend.setOffset((8,22 if events else 6))
        self.shown_events = events
        while len(self.flags)<len(events):
            line = pg.InfiniteLine(angle=90,label="",labelOpts=dict(position=.97,anchors=[(0,0),(1,0)]))
            line.setZValue(2)
            self.p.addItem(line,ignoreBounds=True)
            self.flags.append(line)
        for i,line in enumerate(self.flags):
            line.setVisible(i<len(events))
            if i>=len(events):
                continue
            e = events[i]
            color = {"人工":"#ffc169","报警":"#ff8189","异常":"#ff8189"}.get(e["kind"],"#73a7c7")
            if getattr(line,"event_id",None)==(self.m.event_revision,id(e),len(events)<=4):
                continue
            line.event_id = self.m.event_revision,id(e),len(events)<=4
            line.setPen(pg.mkPen(color,width=1,style=Qt.DotLine))
            line.setValue(e["t"])
            label = "◆ "+e["name"][:14] if len(events)<=4 else "◆"
            line.label.setFormat(label.replace("{","{{").replace("}","}}"))
            line.label.setColor(color)
            line.setToolTip(f"{e['t']:.3f} s  {e['name']}")

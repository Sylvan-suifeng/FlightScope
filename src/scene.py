"""NED/FRD -> east, north, up. Depth-sorted mesh renderer on Qt OpenGL / raster."""

import os
import time
from pyqtgraph.functions import arrayToQPath
import numpy as np
from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from scipy.spatial.transform import Rotation
from data import ATT, POS, MOT, TOR, aligned

HAND = np.array([[0, 1, 0], [1, 0, 0], [0, 0, -1]])
HUB = np.array([[0.46, 0.46, 0], [-0.46, -0.46, 0], [0.46, -0.46, 0], [-0.46, 0.46, 0]])


def stock():
    import trimesh as tm

    parts = []

    def part(center, size, color, angle=0, roundpart=False):
        m = (
            tm.creation.cylinder(radius=size[0], height=size[2], sections=12)
            if roundpart
            else tm.creation.box(size)
        )
        m.apply_transform(tm.transformations.rotation_matrix(angle, [0, 0, 1]))
        m.apply_translation(center)
        m.visual.face_colors = G.QColor(color).getRgb()
        parts.append(m)

    for x, y, z in HUB:
        accent = "#13d6b7" if x > 0 else "#ff8758"
        part([x / 2, y / 2, 0], [0.65, 0.067, 0.052], "#7893a7", np.arctan2(y, x))
        part([x * 0.84, y * 0.84, 0], [0.09, 0.08, 0.058], accent, np.arctan2(y, x))
        for h, r, c in [
            (0, 0.082, "#354a63"),
            (-0.052, 0.069, accent),
            (-0.09, 0.032, "#e1f2ff"),
        ]:
            part([x, y, h], [r, 0, 0.042], c, roundpart=True)
        part([x * 0.78, y * 0.78, 0.10], [0.055, 0.055, 0.17], "#344762")
    for z in [-0.042, 0.042]:
        part([0, 0, z], [0.47, 0.345, 0.036], "#cde0ed")
    part([0, 0, -0.111], [0.29, 0.19, 0.115], "#46617e")
    for x in [-0.094, 0.094]:
        part([x, 0, -0.113], [0.035, 0.205, 0.13], "#182941")
    part([0.212, 0, -0.082], [0.06, 0.23, 0.056], "#1be2c6")
    part([0.255, 0, 0.015], [0.08, 0.12, 0.08], "#192e42")
    part([0, 0, 0.007], [0.26, 0.32, 0.037], "#19766f")
    for y in [-0.36, 0.36]:
        part([0, y, 0.19], [0.88, 0.045, 0.04], "#90a7bb")
    return tm.util.concatenate(parts)


def tracks(s, lo, now):
    out = []
    for topic in [POS, POS + "_setpoint"]:
        t, _ = s.pair(topic + ".x", lo, now)
        t = t[:: max(1, len(t) // 1400)]
        if not len(t):
            out.append(np.empty((0, 3)))
            continue
        cols = []
        for k in "xyz":
            p = s.pair(topic + "." + k, lo - 1, now + 0.25)
            cols.append(aligned(p, t) if len(p[0]) else np.zeros(len(t)))
        a = np.column_stack(cols)
        if topic == POS:
            for k in ("xy_valid", "z_valid", "xy_reset_counter", "z_reset_counter"):
                tx, y = s.pair(POS + "." + k)
                if len(tx):
                    v = y[np.clip(tx.searchsorted(t, "right") - 1, 0, len(tx) - 1)]
                    if k.endswith("valid"):
                        a[v == 0] = np.nan
                    else:
                        a[np.r_[False, v[1:] != v[:-1]]] = np.nan
        if len(t) > 2:
            a[np.r_[False, np.diff(t) > np.median(np.diff(t)) * 4]] = np.nan
        out.append(a @ HAND)
    return out


GL = (
    os.getenv("FS_OPENGL") == "1"
    and os.getenv("QT_QPA_PLATFORM") not in ("offscreen", "minimal")
    and os.getenv("FS_SOFTWARE") != "1"
)


class Scene(QOpenGLWidget if GL else W.QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(230, 160)
        self.last = C.QPointF()
        self._frame_cost = 0.0
        self._last_frame = -1.0
        self._last_snapshot = None
        self.s = None
        self.now = 0
        self.az = -0.65
        self.el = 0.53
        self.zoom = 1.0
        self.pan = np.zeros(2)
        self.camera = "跟随"
        self.model_scale = 1.0
        self.ghost = True
        self.arrows = True
        self.trails = [np.empty((0, 3))] * 2
        self.mesh(stock())

    def mesh(self, m):
        self.faces = np.array(m.triangles)
        self.colors = np.asarray(m.visual.face_colors)[:, :3].astype(float)

    def model(self, path):
        import trimesh

        m = trimesh.load(path, force="mesh", process=False)
        if not len(m.faces) or not np.isfinite(m.vertices).all() or max(m.extents) <= 0:
            raise ValueError("模型无有效网格")
        if len(m.faces) > 15000:
            raise ValueError("请将模型简化至 15000 个三角面以下")
        m.apply_translation(-m.bounds.mean(axis=0))
        m.apply_scale(1.25 / max(m.extents))
        self.mesh(m)
        self.update()

    def wheelEvent(self, e):
        self.zoom = np.clip(self.zoom * 1.15 ** (e.angleDelta().y() / 120), 0.1, 12)
        self.update()

    def mousePressEvent(self, e):
        self.last = e.position()

    def mouseMoveEvent(self, e):
        d = e.position() - self.last
        self.last = e.position()
        if e.buttons() & C.Qt.LeftButton:
            self.az += d.x() * 0.01
            self.el = np.clip(self.el + d.y() * 0.01, -1.56, 1.56)
        else:
            self.pan += [d.x(), d.y()]
        self.update()

    def preset(self, name):
        self.camera = name
        self.az, self.el = {"俯视": (0, 1.57), "侧视": (1.57, 0.01)}.get(
            name, (-0.65, 0.53)
        )
        self.zoom = 1.0
        self.pan[:] = 0
        self.update()

    def request_frame(self, force=False):
        # Only throttle automatic playback, never an explicit camera change.
        stamp = time.perf_counter()
        snapshot = (id(self.s), self.now, self.ghost, self.arrows, self.model_scale)
        if not force:
            if snapshot == self._last_snapshot:
                return
            if stamp - self._last_frame < max(0.040, min(0.15, 2.2 * self._frame_cost)):
                return
        self.update()

    def paintEvent(self, e):
        if GL:
            super().paintEvent(e)
        else:
            self.paintGL()

    def paintGL(self):
        started = time.perf_counter()
        self._last_frame = started
        self._last_snapshot = (
            id(self.s),
            self.now,
            self.ghost,
            self.arrows,
            self.model_scale,
        )
        p = G.QPainter(self)
        try:
            self.draw(p)
        finally:
            p.end()
            self._frame_cost = 0.75 * self._frame_cost + 0.25 * (
                time.perf_counter() - started
            )

    def draw(self, p):
        w, h = self.width(), self.height()
        grad = G.QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, G.QColor("#152842"))
        grad.setColorAt(1, G.QColor("#091320"))
        p.fillRect(self.rect(), grad)
        if self.s is None:
            return
        p.setRenderHint(G.QPainter.Antialiasing)

        def val(t, k):
            return self.s.value(t + "." + k, self.now)

        def fields(t, keys):
            return np.array([val(t, k) for k in keys])

        def quat(target):
            q = fields(
                ATT + ("_setpoint" if target else ""),
                [("q_d" if target else "q") + f"[{i}]" for i in range(4)],
            )
            if np.isfinite(q).all() and np.linalg.norm(q) > 0.1:
                return Rotation.from_quat(q[[1, 2, 3, 0]]).as_matrix()

        rot = quat(False)
        sp = quat(True)
        pos = fields(POS, "xyz") @ HAND
        valid = (
            np.isfinite(pos).all()
            and val(POS, "xy_valid") != 0
            and val(POS, "z_valid") != 0
        )
        if not valid:
            pos = np.zeros(3)
        a, b = self.az, self.el
        cam = np.array(
            [
                [np.cos(a), -np.sin(a), 0],
                [np.sin(a) * np.sin(b), np.cos(a) * np.sin(b), -np.cos(b)],
                [np.sin(a) * np.cos(b), np.cos(a) * np.cos(b), np.sin(b)],
            ]
        )
        fixed = self.camera in ("全景", "俯视", "侧视")
        center = pos.copy()
        extent = 2.6
        if fixed:
            path = np.vstack([*self.trails, pos, np.zeros(3)])
            path = path[np.isfinite(path).all(axis=1)]
            center = (path.max(0) + path.min(0)) * 0.5
            extent = max(4, np.linalg.norm(np.ptp(path, axis=0)) * 1.18)
        scale = min(w, h) / extent * self.zoom
        mid = np.array([w * 0.5, h * 0.52]) + self.pan

        def project(x):
            return (np.asarray(x) - center) @ cam.T * scale

        def screen(x):
            return project(x)[..., :2] + mid

        def pt(x):
            return C.QPointF(float(x[0]), float(x[1]))

        def line(x, y, c, size=1):
            p.setPen(G.QPen(G.QColor(c), size))
            p.drawLine(pt(screen(x)), pt(screen(y)))

        step = max(1, 10 ** np.floor(np.log10(extent / 3)))
        u, v = np.floor(center[:2] / step) * step
        # Batch projection and draw calls instead of crossing the Python/Qt
        # boundary for every endpoint on every frame.
        span = np.arange(-15,16) * step
        grid = np.zeros((2,31,2,3))
        grid[0,:,:,0] = u + span[:,None]
        grid[0,:,:,1] = v + span[[0,-1]]
        grid[1,:,:,0] = u + span[[0,-1]]
        grid[1,:,:,1] = v + span[:,None]
        xy = screen(grid)
        major = np.arange(-15,16) % 5 == 0
        for selected, color in ((~major,"#203750"),(major,"#31465e")):
            p.setPen(G.QPen(G.QColor(color),1))
            p.drawLines([C.QLineF(*points) for points in xy[:,selected].reshape(-1,4).tolist()])
        for arr, c in zip(self.trails, ["#36d4b4", "#649fff"]):
            if len(arr) < 2:
                continue
            # Invalid positions/reset boundaries must stay disconnected.
            xy_path = screen(arr)
            good = np.isfinite(xy_path).all(axis=1)
            if good.sum() < 2:
                continue
            # Keep subpixel duplicates out of the stroke, retaining both
            # endpoints of every finite run and every reset marker.
            moved = np.any(np.diff(np.round(xy_path * 2), axis=0) != 0, axis=1)
            keep = np.r_[True, moved] | ~good | np.r_[~good[1:], True]
            xy_path = xy_path[keep]
            p.setPen(G.QPen(G.QColor(c), 1.5))
            p.drawPath(arrayToQPath(xy_path[:, 0], xy_path[:, 1], connect="finite"))
        ratio = self.model_scale * max(1, extent * 0.062)

        def drone(r, where, ghost):
            tr = r.T @ HAND
            pts = project(self.faces @ tr * ratio + where)
            xy = pts[:, :, :2] + mid
            normals = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
            intensity = np.clip(
                0.71
                + 0.31
                * (normals @ np.array([0.45, -0.7, -0.62]))
                / np.maximum(np.linalg.norm(normals, axis=1), 1e-9),
                0.35,
                1,
            )
            colors = (self.colors * intensity[:, None]).astype(int)
            p.setPen(C.Qt.NoPen)
            # The ghost is a translucent silhouette. Batch all its triangles
            # into one fill. For the solid mesh preserve depth order, batching
            # only consecutive triangles with the same color.
            visible = np.flatnonzero(normals[:, 2] < 0)
            if not ghost:
                visible = visible[np.argsort(-pts[visible, :, 2].mean(1))]
            last = None
            path = G.QPainterPath()
            path.setFillRule(C.Qt.WindingFill)
            points = xy[visible].tolist()
            palette = colors[visible].tolist() if not ghost else None
            for i, ((ax, ay), (bx, by), (cx, cy)) in enumerate(points):
                rgb = (59, 151, 255, 65) if ghost else palette[i]
                if rgb != last:
                    if last is not None:
                        p.fillPath(path, G.QColor(*last))
                        path.clear()
                    last = rgb
                path.moveTo(ax, ay)
                path.lineTo(bx, by)
                path.lineTo(cx, cy)
                path.closeSubpath()
            if last is not None:
                p.fillPath(path, G.QColor(*last))
            p.setBrush(C.Qt.NoBrush)
            for i, hub in enumerate(HUB):
                loc = where + (hub + [0, 0, -0.111]) @ tr * ratio
                t = np.linspace(0, np.pi * 2, 30)
                ring = screen(
                    loc + np.stack([np.cos(t), np.sin(t), 0 * t], 1) @ tr * ratio * 0.32
                )
                speed = val(MOT, f"control[{i}]")
                c = "#649fff" if ghost else "#73e7d7" if i in [0, 2] else "#ffab7c"
                p.setPen(G.QPen(G.QColor(c), 1))
                p.drawPolyline(G.QPolygonF([pt(z) for z in ring]))
                if not ghost and np.isfinite(speed):
                    theta = (
                        self.now
                        * (1 + np.clip(speed, 0, 1) * 19)
                        * (1 if i < 2 else -1)
                        if speed > 0
                        else 0
                    )
                    delta = (
                        np.array([np.cos(theta), np.sin(theta), 0]) @ tr * 0.305 * ratio
                    )
                    line(loc - delta, loc + delta, c, 3)
                    p.drawText(
                        pt(screen(loc)) + C.QPointF(4, -6), f"M{i + 1} {speed:.2f}"
                    )

        if self.ghost and sp is not None:
            drone(sp, pos, True)
        if rot is not None:
            drone(rot, pos, False)
        if self.arrows and rot is not None:
            for vec, label, c in [
                (fields(POS, ["vx", "vy", "vz"]), "v", "#57e79e"),
                (fields(POS, ["ax", "ay", "az"]), "a", "#ff975c"),
                (
                    rot
                    @ fields(
                        "vehicle_thrust_setpoint", [f"xyz[{i}]" for i in range(3)]
                    ),
                    "T",
                    "#ffe370",
                ),
            ]:
                if np.isfinite(vec).all() and np.linalg.norm(vec) > 0.001:
                    tip = pos + vec @ HAND * ratio / (0.35 + np.linalg.norm(vec))
                    line(pos, tip, c, 2)
                    p.drawText(pt(screen(tip)), label)
            for axis, tag, col in zip(rot.T, "XYZ", ["#ff6d71", "#45e1b0", "#8bbaff"]):
                tip = pos + axis @ HAND * 0.49 * ratio
                line(pos, tip, col, 2)
                p.drawText(pt(screen(tip)), tag)
        for vec, label, col in [
            ([1, 0, 0], "E", "#ff9e76"),
            ([0, 1, 0], "N", "#46dbbe"),
            ([0, 0, 1], "U", "#8cbaff"),
        ]:
            o = C.QPointF(42, h - 41)
            q = o + pt((cam @ vec) * 24)
            p.setPen(G.QPen(G.QColor(col), 1.5))
            p.drawLine(o, q)
            p.drawText(q, label)
        p.setPen(G.QColor("#dcf1ff"))
        txt = (
            "无姿态样本"
            if rot is None
            else "   ".join(
                f"{k} {v:+.1f}°"
                for k, v in zip(
                    "RPY", Rotation.from_matrix(rot).as_euler("xyz", degrees=True)
                )
            )
        )
        p.drawText(12, 22, txt)
        p.drawText(
            12,
            42,
            f"相对原点高度 {pos[2]:.2f} m" if valid else "位置缺失或无效 · 仅姿态",
        )
        p.drawText(81, h - 14, "蓝色为目标姿态  /  M 为电机指令示意")

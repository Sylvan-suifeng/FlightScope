"""One monotonic flight clock in seconds. Keys are topic[#instance].field."""

import ast
import csv
import math
from pathlib import Path
import numpy as np
from scipy import signal
from scipy.integrate import cumulative_trapezoid
from scipy.spatial.transform import Rotation

EMPTY = (np.array([]), np.array([]))
ATT = "vehicle_attitude"
POS = "vehicle_local_position"
RATE = "vehicle_angular_velocity"
SP = "vehicle_rates_setpoint"
MOT = "actuator_motors"
TOR = "vehicle_torque_setpoint"
TOPICS = dict(
    height_reference_status="高度参考",
    height_conversion="Z 指令转换",
    vehicle_attitude="机体姿态",
    vehicle_attitude_setpoint="目标姿态",
    vehicle_local_position="本地位置与速度",
    vehicle_local_position_setpoint="位置速度目标",
    vehicle_angular_velocity="机体角速度",
    vehicle_rates_setpoint="目标角速度",
    vehicle_torque_setpoint="力矩指令",
    vehicle_thrust_setpoint="推力指令",
    actuator_motors="电机输出指令",
    rate_ctrl_status="角速度控制器",
    vehicle_status="飞行状态",
    sensor_gyro="陀螺仪",
    sensor_accel="加速度计",
    battery_status="电池状态",
    manual_control_setpoint="遥控输入",
    cpuload="系统负载",
    estimator_status_flags="融合状态",
    estimator_status="状态估计",
    height_status="旧版高度管理",
    vehicle_height="统一高度",
    offboard_motion_setpoint="板外请求",
    offboard_motion_status="运动状态",
    offboard_motion_output="下发目标",
    esc_status="电调反馈",
    vehicle_imu="惯性测量",
    sensor_baro="气压计",
    distance_sensor="测距",
    vehicle_gps_position="卫星定位",
    math="计算曲线",
)
NAMES = dict(
    timestamp="发布时间",
    timestamp_sample="采样时间",
    roll="滚转",
    pitch="俯仰",
    yaw="偏航",
    vx="北向速度",
    vy="东向速度",
    vz="向下速度",
    ax="北向加速度",
    ay="东向加速度",
    az="向下加速度",
    heading="航向",
    x="X 轴",
    y="Y 轴",
    z="Z 轴",
    load="处理器负载",
    ram_usage="内存使用率",
    remaining="剩余电量",
    voltage_v="电压",
    current_a="电流",
    temperature="温度",
    nav_state="导航状态",
    arming_state="解锁状态",
    xy_valid="水平位置有效",
    z_valid="高度有效",
    rollspeed_integ="滚转积分",
    pitchspeed_integ="俯仰积分",
    yawspeed_integ="偏航积分",
    current_distance="当前距离",
    device_id="设备编号",
    throttle="油门",
    rpm="实际转速",
)
HEIGHT_BITS = {
    "home_rel": 512,
    "target_home": 512,
    "target_takeoff": 32,
    "raw_distance": 2,
    "agl": 4,
    "rel": 8,
    "amsl": 16,
    "takeoff_rel": 32,
    "climb_rate": 64,
    "terrain_amsl": 128,
    "takeoff_amsl": 256,
    "target_agl": 4,
    "target_rel": 8,
    "target_amsl": 16,
}


AGL_TARGET = "height_conversion.agl_target_up"
CONVERSION_INPUT = "height_conversion.input_z"
CONVERSION_MODE = "height_conversion.height_mask"
CONVERSION_OP = "height_conversion.operation"


def flag_ok(value, bit):
    # Zero denotes a command event, not an origin edit.
    if not np.isfinite(value) or not 0 <= value <= 65535 or value != int(value):
        return False
    return value == 0 if bit == 0 else (int(value) & bit) == bit


def validity(key):
    t, _, f = key.partition(".")
    bits = dict(
        local_z=1,
        home_z=2,
        takeoff_z=4,
        work_z=8,
        ground_z=32,
        amsl_origin=128,
        home_rel=2,
        launch_rel=4,
        work_rel=8,
        agl=32,
        amsl=128,
    )
    if t == "height_conversion" and f in (
        "input_z",
        "converted_z",
        "applied_z",
        "fixed_ground",
        "agl_target_up",
        "height_mask",
        "type_mask",
        "fault",
        "protection",
    ):
        return CONVERSION_OP, 0
    if t == "height_reference_status" and f == "fusion_mask":
        return t + ".fusion_valid", 1
    if t == "height_reference_status" and f in bits:
        return t + ".valid", bits[f]
    if t == "vehicle_height" and f in ("z", "vz", "ground_z"):
        return t + ".valid", {"z": 1, "vz": 64, "ground_z": 5}[f]
    if t == "offboard_motion_output" and f in (
        "x",
        "y",
        "z",
        "vx",
        "vy",
        "vz",
        "yaw",
        "yaw_rate",
    ):
        return t + ".valid", 1
    if (
        t in ("vehicle_height", "offboard_motion_status", "height_status")
        and f in HEIGHT_BITS
    ):
        return t + (
            ".equivalent_valid" if f.startswith("target_") else ".valid"
        ), HEIGHT_BITS[f]
    return None


def describe(key):
    t, _, f = key.partition(".")
    t = t.split("#")[0]
    name, unit = NAMES.get(f, ""), ""
    if t in ("height_status", "vehicle_height") or t.startswith("offboard_motion_"):
        name = dict(
            z="本地 Z ↓",
            vz="下降速度",
            home_rel="Home 相对高",
            ground_z="地面 Z ↓",
            target_home="等效 Home 目标",
            target_takeoff="等效起飞目标",
            raw_target_z="保护前目标 ↓",
            applied_vz="下发下降速度",
            enabled="专用控制启用",
            heartbeat="本周期有效心跳",
            valid_output="输出有效",
            requested_mode="请求模式",
            rejection="最近拒绝原因",
            response="失效动作",
            xy_mode="水平模式",
            yaw_mode="航向模式",
            mode="垂直模式",
            frame="速度坐标系",
            value="垂直请求",
            action_id="垂直动作编号",
            session="会话",
            sequence="包序号",
            zero_policy="建零方式",
            fusion_valid="融合状态有效",
            blocked="状态禁止接管",
            locked_ground_z="锁定地面 Z",
            configured_ref="配置高度参考",
            yaw_rate="航向角速度",
            raw_distance="下视斜距",
            agl="离地净空",
            rel="工作零点相对高",
            takeoff_rel="起飞原点相对高",
            amsl="海拔高度",
            terrain_amsl="地面海拔",
            takeoff_amsl="起飞地面海拔",
            climb_rate="爬升速度 ↑",
            target_z="保护后目标 ↓",
            applied_z="平滑后目标 ↓",
            target_agl="等效离地目标",
            target_rel="等效相对目标",
            target_amsl="等效海拔目标",
            valid="高度有效位",
            equivalent_valid="等效目标有效位",
            fault="当前失效原因",
            protection="最低保护状态",
            active_mode="当前高度模式",
            active_ref="估计参考",
            fusion_mask="高度融合位",
            origin_version="工作零点版本",
            range_age_ms="测距样本年龄",
            error="上升误差",
            requested_value="请求值（按模式）",
        ).get(f, name)
        if f in HEIGHT_BITS or f in ("target_z", "applied_z", "error", "delta_z"):
            unit = "m"
        if f in ("x", "y", "z", "ground_z", "raw_target_z", "locked_ground_z"):
            unit = "m"
        if f in ("climb_rate", "vx", "vy", "vz", "applied_vz"):
            unit = "m/s"
        if f == "yaw_rate":
            unit = "rad/s"
        if t == "offboard_motion_output" and f == "valid":
            name = "输出有效"
        if f == "range_age_ms":
            unit = "ms"
    if f.startswith(("q[", "q_d[")):
        name = "四元数 " + "wxyz"[int(f[-2])] if f[-2] in "0123" else "四元数"
    if f.startswith(("xyz[", "xyz_derivative[")) and f[-2] in "012":
        name = ["滚转", "俯仰", "偏航"][int(f[-2])]
        name += (
            ("角加速度" if "derivative" in f else "角速度")
            if t == RATE
            else TOPICS.get(t, "")
        )
    if t == MOT and f.startswith("control["):
        name = "电机指令 M" + str(1 + int(f[8:-1]))
    if t.startswith(POS) and f in ["x", "y", "z", "vx", "vy", "vz", "ax", "ay", "az"]:
        unit = ["m", "m/s", "m/s²"][int(f.startswith("v")) + 2 * int(f.startswith("a"))]
        if len(f) == 1:
            name = {"x": "北向位置", "y": "东向位置", "z": "向下位置"}[f]
    if f.startswith("timestamp"):
        unit = "µs"
    if (
        (t == RATE and f.startswith("xyz"))
        or (t == "sensor_gyro" and f in ["x", "y", "z"])
        or (t == SP and f in ["roll", "pitch", "yaw"])
    ):
        unit = "rad/s²" if "derivative" in f else "rad/s"
    if t == "sensor_accel" and f in ["x", "y", "z"]:
        unit = "m/s²"
    if (
        f in ["heading", "yaw", "pitch", "roll"]
        and t != SP
        and t != "manual_control_setpoint"
    ):
        unit = "rad"
    unit = dict(
        voltage_v="V", current_a="A", current_distance="m", temperature="°C"
    ).get(f, unit)
    if t in ("height_reference_status", "height_conversion"):
        codes = dict(
            reset_count="Z 重置计数",
            reset_faults="重置补偿失效次数",
            valid="有效位",
            fusion_mask="高度融合位",
            operation="零点编辑操作",
            height_mask="高度模式掩码",
        )
        if f in codes:
            return codes[f], ""
        names = dict(
            local_z="本地 Z ↓",
            converted_z="换算目标 ↓",
            applied_z="限幅目标 ↓",
            input_z="输入 Z（原参考）",
            agl_target_up="离地目标 ↑",
            home_rel="Home ↓",
            launch_rel="起飞点 ↓",
            work_rel="工作点 ↓",
            agl="离地净空 ↑",
            amsl="海拔 ↑",
            raw_distance="原始测距",
            ground_z="地面 Z ↓",
            home_z="Home 原点",
            work_z="工作原点",
            takeoff_z="起飞原点",
            shift="本地累计平移",
            fixed_ground="锁定地面 Z ↓",
        )
        if f in names:
            return names[f], "m"
    return name, unit


def rate(t):
    if len(t) < 2:
        return 0.0
    dt = np.diff(t[-4096:])
    return 1.0 / np.median(dt) if np.median(dt) > 0 else 0.0


def window(pair, lo, hi):
    t, y = pair
    a, b = t.searchsorted(lo), t.searchsorted(hi, side="right")
    return t[a:b], y[a:b]


def aligned(pair, x):
    t, y = pair
    if len(t) < 2:
        return np.full(len(x), np.nan)
    i = np.clip(np.searchsorted(t, x), 1, len(t) - 1)
    v = np.interp(x, t, y, left=np.nan, right=np.nan)
    v[
        ((t[i] - t[i - 1]) > 3.5 / max(rate(t), 1e-8)) & (x != t[i]) & (x != t[i - 1])
    ] = np.nan
    return v


class Source:
    def __init__(self, label=""):
        self.label = label
        self.series = {}
        self.params = {}
        self.catalog = {}
        self.available = set()
        self.end = 0.0
        self.origin = 0
        self.live = False
        self.formulas = {}

    def add(self, key, t, y):
        if not len(t):
            return
        self.series[key] = (t, np.asarray(y))
        self.catalog[key] = str(self.series[key][1].dtype)
        self.available.add(key.split(".")[0])
        self.end = max(self.end, float(t[-1]))

    def matching(self, key, t):
        x, y = self.series.get(key, EMPTY)
        if not len(x):
            return np.full(len(t), np.nan)
        i = x.searchsorted(t).clip(max=len(x) - 1)
        return np.where(x[i] == t, y[i], np.nan)

    def pair(self, key, lo=None, hi=None):
        if key == AGL_TARGET:
            # Only bare continuous-ground mode uses the status gear convention.
            # An explicit reference override could refer to a different point.
            t, y = self.pair(CONVERSION_INPUT, lo, hi)
            return t, np.where(
                (self.matching(CONVERSION_MODE, t) == 32)
                & (self.matching(CONVERSION_OP, t) == 0),
                -y,
                np.nan,
            )
        pair = self.series.get(key, EMPTY)
        return pair if lo is None else window(pair, lo, hi)

    def observed(self, key, lo, hi):
        t, y = self.pair(key, lo, hi)
        check = validity(key)
        if not check or not len(t):
            return t, y
        flag, bit = check
        flags = self.matching(flag, t)
        finite = (
            np.isfinite(flags)
            & (flags >= 0)
            & (flags <= 65535)
            & (flags == np.floor(flags))
        )
        masks = np.where(finite, flags, 0).astype(np.int64)
        ok = finite & ((masks == 0) if bit == 0 else ((masks & bit) == bit))
        return t, np.where(ok, y, np.nan)

    def sample_valid(self, key, x):
        check = validity(key)
        if check is None:
            return True
        flag, bit = check
        t, v = self.series.get(flag, EMPTY)
        i = t.searchsorted(x)
        return i < len(t) and t[i] == x and flag_ok(v[i], bit)

    def value(self, key, x, default=np.nan):
        t, y = self.pair(key)
        i = t.searchsorted(x, side="right") - 1
        if i < 0 or x - t[i] > max(0.25, 3 * (t[i] - t[i - 2]) if i > 1 else 0):
            return default
        if validity(key):
            _, v = self.observed(key, t[i], t[i])
            return float(v[0]) if len(v) else default
        return float(y[i])

    def compute(self, name, expr, keys):
        if not keys or len(keys) > 12 or any(k.startswith("math.") for k in keys):
            raise ValueError("请选择 1–12 个原始变量")
        pairs = [self.observed(k, 0, self.end) for k in keys]
        if min(len(p[0]) for p in pairs) < 2:
            raise ValueError("输入样本不足")
        t = max(pairs, key=lambda p: len(p[0]))[0]
        env = {chr(i + 65): aligned(p, t) for i, p in enumerate(pairs)}
        y = calculate(expr, t, env)
        self.formulas[name] = (expr, keys)
        self.add(name, t, y)

    def derive(self):
        for topic, q in [(ATT, "q"), (ATT + "_setpoint", "q_d")]:
            keys = [f"{topic}.{q}[{i}]" for i in range(4)]
            if not all(k in self.series for k in keys):
                continue
            t = self.pair(keys[0])[0]
            original = t
            anglekey = topic + ".roll"
            old = self.pair(anglekey)[0]
            if self.live and len(old):
                t = t[t.searchsorted(old[-1], "right") :]
                if not len(t):
                    continue
            a = np.column_stack(
                [aligned(self.pair(k, t[0] - 1, t[-1] + 1), t) for k in keys]
            )
            valid = np.isfinite(a).all(1) & (np.linalg.norm(a, axis=1) > 0.1)
            if not valid.any():
                continue
            angles = np.full((len(t), 3), np.nan)
            angles[valid] = Rotation.from_quat(a[valid][:, [1, 2, 3, 0]]).as_euler(
                "xyz"
            )
            for j, k in enumerate(["roll", "pitch", "yaw"]):
                key = topic + "." + k
                ot, ov = self.pair(key)
                if self.live and len(ot):
                    first = ot.searchsorted(original[0])
                    self.add(key, np.r_[ot[first:], t], np.r_[ov[first:], angles[:, j]])
                else:
                    self.add(key, t, angles[:, j])


def load(path, review=True):
    u = None
    s = Source(Path(path).name)
    if str(path).lower().endswith(".csv"):
        rows = {}
        with open(path, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                try:
                    stamp, value = int(row["timestamp_us"]), float(row["value"])
                except (ValueError, TypeError):
                    if Path(path).name == "samples.csv":
                        continue
                    raise
                rows.setdefault(row["key"], []).append((stamp, value))
        s.origin = min((stamp for values in rows.values() for stamp,_ in values), default=0)
        for k, x in rows.items():
            t, y = np.array(sorted(x)).T
            s.add(k, (t - s.origin) * 1e-6, y)
    else:
        from pyulog import ULog

        u = ULog(str(path))
        s.params = u.initial_parameters
        s.origin = int(u.start_timestamp)
        for d in u.data_list:
            topic = d.name + (f"#{d.multi_id}" if d.multi_id else "")
            if "timestamp" not in d.data:
                continue
            t = (d.data["timestamp"].astype(float) - s.origin) * 1e-6
            good = np.isfinite(t) & (t >= 0)
            good &= np.diff(np.maximum.accumulate(t), prepend=-np.inf) > 0
            use = good.all()
            if not use:
                t = t[good]
            for k, y in d.data.items():
                if y.dtype.kind in "biuf":
                    s.add(topic + "." + k, t, y if use else y[good])
    if not s.series:
        raise ValueError("未发现包含时间戳的数值字段")
    s.derive()
    if review:
        from review import index
        index(s, path, u)
    return s


def demo():
    s = Source("模拟飞行  ·  120 s")
    s.origin = 1000000
    t = np.arange(0, 120, 0.002)
    rng = np.random.default_rng(3576)

    def put(topic, fields, stride=1):
        fields["timestamp"] = s.origin + np.round(t * 1e6)
        for name, v in fields.items():
            s.add(
                topic + "." + name, t[::stride], np.broadcast_to(v, t.shape)[::stride]
            )

    def vec(v, prefix="xyz"):
        return {f"{prefix}[{i}]": x for i, x in enumerate(v)}

    put(
        "vehicle_status",
        dict(
            arming_state=np.where((t >= 1) & (t < 119), 2, 1),
            nav_state=np.where(t < 30, 2, 14),
            failsafe=0,
        ),
        50,
    )
    put("vehicle_land_detected", dict(landed=(t < 2) | (t >= 118)), 50)
    u = np.clip(t / 6, 0, 1) * np.clip((120 - t) / 6, 0, 1)
    angles = lambda a: np.column_stack(
        [0.21 * np.sin(a * 1.65), 0.13 * np.cos(a * 1.23), 0.5 * np.sin(0.44 * a)]
    )
    actual = angles(t) * u[:, None]
    target = angles(t + 0.16) * u[:, None]
    for topic, arr, f in [(ATT, actual, "q"), (ATT + "_setpoint", target, "q_d")]:
        put(
            topic,
            vec(Rotation.from_euler("xyz", arr).as_quat()[:, [3, 0, 1, 2]].T, f),
            5,
        )
    w = np.gradient(actual, 0.002, axis=0).T
    sp = np.gradient(target, 0.002, axis=0).T
    vib = 0.065 * np.sin(2 * np.pi * 83 * t) + 0.023 * np.sin(2 * np.pi * 164 * t)
    put(RATE, vec(w + vib * 0.25))
    put(SP, dict(zip(["roll", "pitch", "yaw"], sp)), 2)
    put(TOR, vec((sp - w) * 0.8 + vib * 0.4))
    put("vehicle_thrust_setpoint", vec([0, 0, -0.52 * u]), 2)
    for i in range(2):
        put(
            "sensor_gyro" + ("#1" if i else ""),
            dict(zip("xyz", w + vib * (i + 1) + rng.normal(0, 0.01, w.shape))),
        )
    put("sensor_accel", dict(x=vib * 3, y=vib * 2, z=-9.81 + vib * 4))
    for i in range(2):
        p = (
            np.array(
                [
                    6 * np.sin(0.22 * t + i * 0.06),
                    4 * np.sin(0.44 * t + i * 0.12),
                    -3 - 0.48 * np.cos(0.4 * t + i * 0.07),
                ]
            )
            * u
        )
        put(
            POS + ("_setpoint" if i else ""),
            dict(
                zip(
                    ["x", "y", "z", "vx", "vy", "vz", "ax", "ay", "az"],
                    [
                        *p,
                        *np.gradient(p, 0.002, axis=1),
                        *np.gradient(np.gradient(p, 0.002, axis=1), 0.002, axis=1),
                    ],
                )
            ),
            10,
        )
    put(
        MOT,
        vec(
            [u * (0.5 + 0.12 * np.sin(2 * t + j) + vib * 0.2) for j in range(4)],
            "control",
        ),
        2,
    )
    put(
        "battery_status",
        dict(remaining=1 - t * 0.004, voltage_v=25 - t * 0.02, current_a=11 * u),
        250,
    )
    put(
        "manual_control_setpoint",
        dict(roll=target[:, 0], pitch=target[:, 1], yaw=target[:, 2], throttle=u * 0.5),
        10,
    )
    put("cpuload", dict(load=0.26 + 0.03 * np.sin(t), ram_usage=0.41), 250)
    z = (3 + 0.48 * np.cos(0.4 * t)) * u
    good = (t < 12) | (t > 16)
    zero = np.where(t >= 65, 3, 0)
    height = dict(
        z=-z,
        vz=-np.gradient(z, 0.002),
        climb_rate=np.gradient(z, 0.002),
        agl=np.where(good, z, np.nan),
        rel=z - zero,
        takeoff_rel=z,
        home_rel=z + 0.2,
        amsl=480 + z,
        raw_distance=np.where(good, z + 0.025, np.nan),
        ground_z=np.where(good, 0, np.nan),
        terrain_amsl=np.where(good, 480, np.nan),
        takeoff_amsl=480,
        valid=np.where(good, 1023, 889),
        origin_version=1 + (t >= 65).astype(int),
        active_ref=4,
        configured_ref=0,
        fusion_mask=np.where(good, 7, 3),
        fusion_valid=1,
        heading=actual[:, 2],
        zero_policy=0,
        offboard=1,
        armed=1,
    )

    hold = ~good
    goal = np.where(hold, -z[np.searchsorted(t, 12)], -3 * u)
    # Demo Z is latched on range loss and slew-limited after recovery.
    smooth = np.zeros_like(goal)
    for i in range(10, len(goal), 10):
        prev = smooth[i - 1]
        smooth[i : i + 10] = (
            goal[i] if hold[i] else prev + max(-0.03, min(0.03, goal[i] - prev))
        )
    vx, vy = np.gradient(p[:2], 0.002, axis=1)
    yaw_rate = np.gradient(actual[:, 2], 0.002)
    put(
        "height_reference_status",
        dict(
            local_z=-z,
            work_z=-zero,
            home_z=0.2,
            takeoff_z=0,
            ground_z=height["ground_z"],
            home_rel=-z - 0.2,
            work_rel=zero - z,
            launch_rel=-z,
            amsl=480 + z,
            agl=height["agl"],
            raw_distance=height["raw_distance"],
            valid=np.where(good, 255, 207),
            origin_version=height["origin_version"],
            fusion_mask=height["fusion_mask"],
            fusion_valid=1,
            reset_count=0,
            reset_faults=0,
            shift=0,
            custom=(t >= 65),
            frozen=(t > 0.2),
        ),
        10,
    )
    put(
        "height_conversion",
        dict(
            input_z=-3 * u,
            converted_z=np.where(hold, np.nan, goal),
            applied_z=smooth,
            protection=np.where(hold, 4, 0),
            fault=np.where(hold, 3, 0),
            height_mask=32,
            type_mask=1507,
            instance=0,
            action_id=1,
            operation=0,
        ),
        10,
    )
    put(
        "trajectory_setpoint",
        {
            "velocity[0]": vx,
            "velocity[1]": vy,
            "position[2]": smooth,
            "yawspeed": yaw_rate,
        },
        10,
    )
    put(
        "estimator_status",
        dict(
            hgt_test_ratio=0.1 + 0.03 * np.sin(t),
            vel_test_ratio=0.15 + 0.05 * np.sin(t),
            pos_test_ratio=0.17 + 0.04 * np.cos(t),
        ),
        50,
    )
    s.derive()
    return s


def calculate(expr, t, env):
    """Interpret a limited numeric expression. Never dispatch arbitrary Python."""
    if len(expr) > 240:
        raise ValueError("表达式过长")

    def avg(x, n):
        if not np.isscalar(n) or not 1 <= n <= min(len(t), 4096):
            raise ValueError("窗口超出范围")
        return (
            signal.fftconvolve(x, np.ones(int(n)) / int(n), mode="same")
            if np.isfinite(x).all()
            else np.convolve(x, np.ones(int(n)) / int(n), mode="same")
        )

    def low(x, hz):
        sos = signal.butter(3, hz, fs=rate(t), output="sos")
        return signal.sosfiltfilt(sos, x)

    funcs = dict(
        sin=np.sin,
        cos=np.cos,
        tan=np.tan,
        sqrt=np.sqrt,
        abs=np.abs,
        deg=np.rad2deg,
        diff=lambda x: np.gradient(x, t),
        integ=lambda x: cumulative_trapezoid(x, t, initial=0),
        mean=avg,
        low=low,
    )
    ops = {
        ast.Add: np.add,
        ast.Sub: np.subtract,
        ast.Mult: np.multiply,
        ast.Div: np.divide,
        ast.Pow: np.power,
    }

    def visit(n):
        if isinstance(n, ast.Name) and n.id in env:
            return env[n.id]
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return float(n.value)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -visit(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in ops:
            return ops[type(n.op)](visit(n.left), visit(n.right))
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id in funcs
            and not n.keywords
        ):
            return funcs[n.func.id](*map(visit, n.args))
        raise ValueError("变量或函数不支持")

    with np.errstate(all="ignore"):
        y = visit(ast.parse(expr.strip(), mode="eval").body)
    return np.broadcast_to(y, t.shape).copy()


def spectrum(pair, n, win, psd):
    t, y = pair
    if len(t) < 16:
        raise ValueError("至少需要 16 个有效样本")
    dt = np.diff(t)
    step = np.median(dt)
    if step <= 0:
        raise ValueError("时间戳异常")
    gaps = (
        np.flatnonzero(
            (dt > step * 2.5) | (dt <= 0) | ~np.isfinite(y[:-1]) | ~np.isfinite(y[1:])
        )
        + 1
    )
    a, b = max(zip(np.r_[0, gaps], np.r_[gaps, len(t)]), key=lambda z: z[1] - z[0])
    t, y = t[a:b], y[a:b]
    if len(t) < 16:
        raise ValueError("连续样本不足")
    fs = (len(t) - 1) / (t[-1] - t[0])
    y = np.interp(np.linspace(t[0], t[-1], len(t)), t, y)
    n = min(n, len(y))
    f, x, z = signal.spectrogram(
        y,
        fs,
        window=win,
        nperseg=n,
        noverlap=n // 2,
        scaling="density" if psd else "spectrum",
    )
    amp = z.mean(axis=1) if psd else np.sqrt(2 * z.mean(axis=1))
    note = f"{fs:.1f} Hz  ·  N={n}  ·  Δf {fs / n:.2f} Hz"
    if len(gaps):
        note += f"  ·  {len(gaps)} 处间断，仅分析最长连续段"
    if np.std(np.diff(t)) * fs > 0.1:
        note += "  ·  非均匀采样，已插值"
    return f, amp, t[0] + x, 10 * np.log10(np.maximum(z, 1e-20)), note

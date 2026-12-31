"""Read-only log indexing. No replay or synthetic telemetry is needed for reports."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import lzma
import re
import struct
import numpy as np

POS = "vehicle_local_position."
ARM = "vehicle_status.arming_state"
LAND = "vehicle_land_detected.landed"
MODE = "vehicle_status.nav_state"
FAIL = "vehicle_status.failsafe"
STATE_KEYS = (MODE, ARM, LAND, POS+"z", "battery_status.voltage_v")
MODES = {0:"手动", 1:"定高", 2:"定点", 3:"任务", 4:"盘旋", 5:"返航",
         14:"板外", 17:"起飞", 18:"降落", 19:"跟随", 20:"精准降落"}


def file_id(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            digest.update(block)
    return digest.hexdigest()


def utc(us):
    if 946684800000000 <= us < 4102444800000000:
        return datetime.fromtimestamp(us/1e6, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    return ""


def event_text(components, ident, raw, translations):
    group = components.get(str(ident >> 24), {})
    key = str(ident & 0xffffff)
    spec = next((g["events"][key] for g in group.get("event_groups", {}).values()
                 if key in g["events"]), {})
    text = spec.get("message", "")
    local = translations.get(spec.get("name"))
    if local and sorted(re.findall(r"\{\d+", text)) == sorted(re.findall(r"\{\d+", local)):
        text = local
    if not text:
        return f"PX4 事件 ID {ident}"
    formats = {"float":"f","double":"d","bool":"?","uint8_t":"B","int8_t":"b",
               "uint16_t":"H","int16_t":"h","uint32_t":"I","int32_t":"i",
               "uint64_t":"Q","int64_t":"q"}
    offset = 0
    for index, arg in enumerate(spec.get("arguments", []), 1):
        typ = arg["type"]
        enum = group.get("enums", {}).get(typ, {})
        if "::" in typ:
            ns, name = typ.split("::", 1)
            enum = next((c.get("enums", {}).get(name, {}) for c in components.values()
                         if c.get("namespace")==ns), {})
        fmt = formats.get(enum.get("type", typ))
        if not fmt or offset+struct.calcsize("<"+fmt)>len(raw):
            break
        value = struct.unpack_from("<"+fmt, raw, offset)[0]
        offset += struct.calcsize("<"+fmt)
        label = enum.get("entries", {}).get(str(value), {}).get("description")
        text = re.sub(r"\{"+str(index)+r"(?::[^}]*)?\}", lambda _: label or str(value), text)
    return text


def messages(u, source):
    if u is None:
        return
    for msg in u.logged_messages:
        level = int(msg.log_level)
        if level >= 48:
            level -= 48
        yield (msg.timestamp-source.origin)/1e6, str(msg.message), "报警" if level<=4 else "飞控"
    components = {}
    try:
        chunks = u.msg_info_multiple_dict["metadata_events"][0]
        decoder = lzma.LZMADecompressor(memlimit=96*1024**2)
        data = decoder.decompress(b"".join(chunks), max_length=8*1024**2)
        if decoder.eof:
            components = json.loads(data)["components"]
    except (KeyError, IndexError, ValueError, TypeError, lzma.LZMAError):
        pass
    names = Path(__file__).resolve().parents[1]/"assets"/"event_titles.json"
    translations = json.loads(names.read_text("utf8")) if names.is_file() else {}
    for d in u.data_list:
        if d.name != "event":
            continue
        a = d.data
        for i, stamp in enumerate(a["timestamp"]):
            level = int(a["log_levels"][i]) & 15
            if level >= 8:  # protocol-only summary
                continue
            ident = int(a["id"][i])
            try:
                raw = bytes(int(a[f"arguments[{j}]"][i]) for j in range(25))
                text = event_text(components, ident, raw, translations)
            except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                text = f"PX4 事件 ID {ident}"
            yield (int(stamp)-source.origin)/1e6, text, "报警" if level<=4 else "飞控"


def transitions(source, key):
    t, v = source.pair(key)
    if len(t):
        valid = np.isfinite(v)
        t, v = t[valid], v[valid]
        if len(t):
            for i in np.flatnonzero(np.r_[True, v[1:]!=v[:-1]]):
                yield float(t[i]), float(v[i]), float(v[i-1]) if i else None


def value(source, key, x):
    v = source.value(key, x)
    return float(v) if np.isfinite(v) else ""


def index(source, path, u=None):
    events, sorties = [], []
    info = {"任务名称":Path(path).stem}
    date = utc(int(u.msg_info_dict.get("boot_time_utc_us",0))+source.origin) if u else ""
    for stem in ("vehicle_gps_position.", "sensor_gps."):
        t, fix = source.pair(stem+"fix_type")
        if not len(t):
            continue
        lat = source.matching(stem+"latitude_deg",t)
        lon = source.matching(stem+"longitude_deg",t)
        if not np.isfinite(lat).any():
            lat = source.matching(stem+"lat", t)*1e-7
            lon = source.matching(stem+"lon", t)*1e-7
        valid = (fix>=3)&(fix<=6)&(abs(lat)<=90)&(abs(lon)<=180)
        if valid.any():
            i = int(np.argmax(valid))
            info.update(纬度=f"{lat[i]:.7f}", 经度=f"{lon[i]:.7f}")
            if not date:
                us = source.matching(stem+"time_utc_usec",t)[i]
                if np.isfinite(us):
                    date = utc(float(us)-t[i]*1e6)
            break

    def add(t, msg, kind="自动"):
        if t < -0.01:
            return
        t = max(0., float(t))
        source.end = max(source.end, t)
        events.append(dict(t=t, name=msg, kind=kind,
                           key=kind in ("报警","异常") or msg in ("解锁","上锁","起飞","降落"),
                           state=[value(source,k,t) for k in STATE_KEYS]))

    for args in messages(u, source):
        add(*args)
    current = None
    for t,v,prev in transitions(source, ARM):
        if v==2:
            current = dict(start=t)
            sorties.append(current)
            add(t,"解锁" if prev is not None else "日志开始时已解锁")
        elif prev==2:
            current["end"] = t
            add(t,"上锁")
    airborne = []
    for t,v,prev in transitions(source, LAND):
        if not v:
            airborne.append([t,source.end])
        elif airborne:
            airborne[-1][1] = t
        if prev is not None:
            add(t,"降落" if v else "起飞")
    for item in sorties:
        item.setdefault("end",source.end)
        flights = [(max(x,item["start"]),min(y,item["end"])) for x,y in airborne
                   if x<item["end"] and y>item["start"]]
        if flights:
            item.update(takeoff=flights[0][0],land=flights[-1][1])
    changes = {MODE:"飞行模式", FAIL:"失效保护", POS+"z_reset_counter":"Z 重置",
               POS+"xy_reset_counter":"XY 重置", POS+"z_valid":"高度有效",
               POS+"xy_valid":"水平位置有效","vehicle_gps_position.fix_type":"GPS 定位",
               "vehicle_status.failure_detector_status":"故障检测",
               "estimator_status.filter_fault_flags":"估计器故障",
               "battery_status.warning":"电池警告"}
    for k,label in changes.items():
        for t,v,prev in transitions(source,k):
            flag = k in (FAIL,"vehicle_status.failure_detector_status",
                         "estimator_status.filter_fault_flags","battery_status.warning")
            if prev is None and not (flag and v):
                continue
            def show(n):
                if n is None:
                    return "初始"
                return MODES.get(n,f"{n:g}") if k==MODE else f"{n:g}"
            bad = (flag and v) or k.endswith("counter") or (k.endswith("valid") and not v) or (k.endswith("fix_type") and v<3)
            add(t,f"{label}  {show(prev)} → {show(v)}","异常" if bad else "自动")
    events.sort(key=lambda e:e["t"])
    source.review = dict(id=file_id(path), date=date, info=info, events=events,
                         sorties=sorties, airborne=airborne,
                         land_known=bool(len(source.pair(LAND)[0])))


def field_stats(source, start, end):
    for key in sorted(source.catalog):
        t, y = source.observed(key,start,end)
        if not len(t):
            continue
        v = y[np.isfinite(y)].astype(float)
        stats = [float(x) for x in (v.min(), v.max(), v.mean(), v.std(),
                 np.sqrt(np.mean(v*v)), np.ptp(v))] if len(v) else [None]*6
        yield [key,len(v),*stats,len(y)-len(v)]


def metrics(source,start,end):
    """Prefer launch-relative height. Skip unknown flags and discontinuous segments."""
    values = {}
    def add(name, v):
        v = v[np.isfinite(v)]
        if len(v):
            values[name] = float(np.max(v))
    t,h = source.observed("height_reference_status.launch_rel",start,end)
    if np.isfinite(h).any():
        add("最高起飞相对高度 m",-h.astype(float))
    else:
        land = next((t for t,v,_ in transitions(source,LAND) if v==0),0.)
        t,z = source.pair(POS+"z",0,end)
        if len(t):
            ok = (source.matching(POS+"z_valid",t)==1)&np.isfinite(z)
            resets = source.matching(POS+"z_reset_counter",t)
            left = np.flatnonzero(ok & (t<=land))
            if ok.any():
                i = left[-1] if len(left) else int(np.argmax(ok))
                if np.isfinite(resets[i]):
                    ok &= resets==resets[i]
                add("相对基准最大上升 m（首个离地前或首个有效 Z）",
                    float(z[i])-z[ok & (t>=start)].astype(float))
    t,vx = source.pair(POS+"vx",start,end)
    if len(t):
        vy,vz = [source.matching(POS+k,t) for k in ("vy","vz")]
        valid = (source.matching(POS+"v_xy_valid",t)==1)&(source.matching(POS+"v_z_valid",t)==1)
        add("最大三维速度 m/s",np.hypot(np.hypot(vx,vy),vz)[valid])
    t,x = source.pair(POS+"x",start,end)
    if len(t)>1:
        y = source.matching(POS+"y",t)
        reset = source.matching(POS+"xy_reset_counter",t)
        good = (source.matching(POS+"xy_valid",t)==1)&np.isfinite(x)&np.isfinite(y)
        dt = np.diff(t)
        use = good[1:]&good[:-1]&(dt>0)&(dt<=1)&(reset[1:]==reset[:-1])
        if LAND in source.series:
            lt,lv = source.pair(LAND)
            idx = lt.searchsorted(t,"right")-1
            flying = (idx>=0)&(lv[idx]==0)
            use &= flying[1:]&flying[:-1]
            label = "空中水平轨迹长度 m"
        else:
            label = "水平轨迹长度 m（含地面）"
        if use.any():
            values[label] = float(np.hypot(np.diff(x),np.diff(y))[use].sum())
    return values

"""A4 test record and machine-readable detail sheets."""

import csv, math
from collections import Counter
from functools import lru_cache
from data import (
    validity,
    flag_ok,
    AGL_TARGET,
    CONVERSION_MODE,
    CONVERSION_INPUT,
)


from review import field_stats, metrics, value
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter as col
from openpyxl.worksheet.page import PageMargins


@lru_cache(maxsize=4096)
def rule(key):
    return validity(key)


def stats(path, origin, start, end):
    values = {}
    excluded = Counter()

    def accumulate(k, v):
        n, lo, hi, m, m2, r = values.get(k, (0, v, v, 0.0, 0.0, 0.0))
        delta = v - m
        m += delta / (n + 1)
        values[k] = (
            n + 1,
            min(v, lo),
            max(v, hi),
            m,
            m2 + delta * (v - m),
            r + v * v,
        )

    # CSV can be grouped by field, or interleaved across UDP packets. Join
    # the flags by absolute microseconds, never by the nearest sample.
    flags = {}
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                key = row.get("key") or ""
                if not key.endswith(
                    (
                        ".valid",
                        ".operation",
                        ".height_mask",
                        ".fusion_valid",
                        ".equivalent_valid",
                    )
                ):
                    continue
                try:
                    us = int(row["timestamp_us"])
                    v = float(row["value"])
                except (KeyError, TypeError, ValueError):
                    continue
                if start <= (us - origin) * 1e-6 <= end:
                    flags.setdefault(key, {})[us] = v
    if path.exists():
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                try:
                    v = float(row["value"])
                    t = (int(row["timestamp_us"]) - origin) * 1e-6
                except (TypeError, ValueError):
                    continue
                if not start <= t <= end:
                    continue
                k = row["key"]
                if not k:
                    continue
                # The derived AGL target is computed from original samples below.
                if k == AGL_TARGET:
                    continue
                test = rule(k)
                if not math.isfinite(v) or (
                    test
                    and not flag_ok(
                        flags.get(test[0], {}).get(int(row["timestamp_us"]), math.nan),
                        test[1],
                    )
                ):
                    excluded[k] += 1
                    continue
                if (
                    k == CONVERSION_INPUT
                    and flags.get(CONVERSION_MODE, {}).get(int(row["timestamp_us"]))
                    == 32
                ):
                    accumulate(AGL_TARGET, -v)
                accumulate(k, v)
    for k, (n, a, b, m, m2, r) in values.items():
        yield [
            k,
            n,
            a,
            b,
            m,
            math.sqrt(max(0, m2 / n)),
            math.sqrt(r / n),
            b - a,
            excluded[k],
        ]
    for k in sorted(excluded.keys() - values.keys()):
        yield [k, 0, None, None, None, None, None, None, excluded[k]]


def clean(cell, v):
    if isinstance(v, str):
        v = "".join(x for x in v if x in "\t\n" or ord(x) >= 32)
    cell.value = v
    if isinstance(v, str):
        cell.data_type = "s"


def workbook(doc, root, dst, sortie=None, source=None, selection=None):
    start, end = (sortie or doc)["start"], (sortie or doc).get("end", doc["end"])
    if selection:
        start, end = max(start,selection[0]), min(end,selection[1])
        if start >= end:
            raise ValueError("选区与记录无交集")
    sorties = []
    for entry in ([sortie] if sortie else doc["sorties"]):
        if entry["start"] > end or entry.get("end",doc["end"]) < start:
            continue
        item = entry.copy()
        for k in ("start","takeoff","land","end"):
            if k in item and not start <= item[k] <= end:
                del item[k]
        sorties.append(item)
    events = sorted((i for i in doc["events"] if start-1e-7 <= i["t"] <= end+1e-7),key=lambda i:i["t"])
    keys = [i for i in events if i["key"]]
    info = doc["info"]
    wb = Workbook()
    s = wb.active
    s.title = "测试记录"
    navy = "15334C"
    teal = "087D77"
    pale = "E4F1F2"
    ink = "193748"

    def style(c, bg, fg, bold=False, size=10, align="center"):
        c.fill = PatternFill("solid", fgColor=bg)
        c.font = Font(name="Microsoft YaHei", size=size, bold=bold, color=fg)
        c.alignment = Alignment(horizontal=align, vertical="center", shrink_to_fit=True)
        side = Side(style="thin", color="BBCDD4")
        c.border = Border(left=side, right=side, top=side, bottom=side)

    def line(n, items, band=False, h=23):
        s.row_dimensions[n].height = h
        i = 1
        for j, (width, text) in enumerate(items):
            if width > 1:
                s.merge_cells(
                    start_row=n, start_column=i, end_row=n, end_column=i + width - 1
                )
            c = s.cell(n, i)
            clean(c, text)
            if band:
                style(
                    c,
                    navy if n == 1 else teal,
                    "FFFFFF",
                    True,
                    16 if n == 1 else 10,
                    "center" if n == 1 else "left",
                )
            else:
                style(c, pale if j % 2 == 0 else "FFFFFF", ink, j % 2 == 0)
            i += width

    def pair(n, a, b):
        line(n, [(2, a), (4, info.get(a, "")), (2, b), (4, info.get(b, ""))])

    for i in range(1, 13):
        s.column_dimensions[col(i)].width = 7.7
    line(1, [(12, "飞行测试记录    /    FLIGHTSCOPE")], True, 36)
    line(
        2,
        [
            (2, "任务名称"),
            (4, info.get("任务名称", "")),
            (2, "记录时间"),
            (4, doc["date"]),
        ],
    )
    pair(3, "机型", "机号")
    pair(4, "测试人员", "飞行人员")
    pair(5, "安全员", "起飞重量kg")
    pair(6, "天气", "风速")
    pair(7, "纬度", "经度")
    line(8, [(2, "地点"), (4, info.get("地点", "")), (2, "数据源"), (4, doc["source"])])
    line(9, [(2, "测试目的"), (10, info.get("测试目的", ""))], h=34)
    line(10, [(12, "  01    飞行概况    /    时间按数据源时钟计算")], True)
    line(
        11,
        [
            (2, "架次"),
            (2, len(sorties)),
            (2, "记录时长"),
            (2, f"{end - start:.1f} s"),
            (2, "异常与报警"),
            (2, sum(e["kind"] in ("异常", "报警") for e in events)),
        ],
    )
    air = [
        i["land"] - i["takeoff"]
        for i in sorties
        if "land" in i and "takeoff" in i and i["land"] >= i["takeoff"]
    ]
    if doc.get("land_known"):
        air = [max(0,min(b,end)-max(a,start)) for a,b in doc["airborne"]] or [0]
    elif selection or sortie:
        air = [max(0,min(e["land"],end)-max(e["takeoff"],start))
               for e in doc["sorties"] if "land" in e and "takeoff" in e]
    line(
        12,
        [
            (2, "空中时长"),
            (3, f"{sum(air):.1f} s" if air else ""),
            (2, "范围 / 秒"),
            (5, f"{start:.3f} – {end:.3f}  " + ("完成" if doc["complete"] else "进行中 / 中断")),
        ],
    )
    line(
        13,
        [
            (
                12,
                f"  02    重点事件    /    选中 {len(keys)} 条，首页最多 6 条，完整内容见事件明细",
            )
        ],
        True,
    )
    for j in range(6):
        e = keys[j] if j < len(keys) else None
        line(
            14 + j,
            [
                (2, f"{e['t']:.3f} s" if e else ""),
                (2, e["kind"] if e else ""),
                (8, e["name"] if e else ""),
            ],
        )
    line(20, [(12, "  03    结果与复核")], True)
    for i, k in enumerate(["结论", "备注"]):
        line(21 + i, [(2, k), (10, info.get(k, ""))], h=49)
    line(23, [(2, "测试签字"), (4, ""), (2, "飞行签字"), (4, "")], h=36)
    s.print_area = "A1:L23"
    s.sheet_view.showGridLines = False
    s.print_options.horizontalCentered = True
    s.page_setup.paperSize = s.PAPERSIZE_A4
    s.page_setup.orientation = "portrait"
    s.page_setup.fitToWidth = s.page_setup.fitToHeight = 1
    s.sheet_properties.pageSetUpPr.fitToPage = True
    s.page_margins = PageMargins(
        left=0.34, right=0.34, top=0.4, bottom=0.4, header=0.15, footer=0.15
    )

    def tab(name, headers, rows, widths=()):
        w = wb.create_sheet(name)
        w.freeze_panes = "B2"
        w.sheet_view.showGridLines = False
        for i, x in enumerate(headers, 1):
            c = w.cell(1, i)
            clean(c, x)
            style(c, navy, "FFFFFF", True)
            w.column_dimensions[col(i)].width = (
                widths[i - 1] if len(widths) >= i else min(48, max(16, len(x) + 4))
            )
        w.row_dimensions[1].height = 26
        for i, row in enumerate(rows, 2):
            for j, v in enumerate(row, 1):
                c = w.cell(i, j)
                clean(c, v)
                if i % 2 == 0:
                    c.fill = PatternFill("solid", fgColor="ECF4F6")
                if isinstance(v, float):
                    c.number_format = "0.0000000"
        w.auto_filter.ref = w.dimensions
        w.page_setup.paperSize = w.PAPERSIZE_A4
        w.page_setup.orientation = "landscape"
        w.page_setup.fitToWidth = 1
        w.page_setup.fitToHeight = 0
        w.sheet_properties.pageSetUpPr.fitToPage = True
        w.print_title_rows = "1:1"
        if name in ("事件明细","异常记录"):
            for cell in list(w["C"])[1:]:
                cell.alignment = Alignment(wrap_text=True,vertical="center")
                w.row_dimensions[cell.row].height = 20 * max(1, (len(str(cell.value))+26)//27)

    headers = [
        "时间 s",
        "类型",
        "说明",
        "模式",
        "解锁状态",
        "着陆",
        "本地 Z m",
        "电压 V",
    ]
    for name, items in [
        ("事件明细", events),
        ("异常记录", [i for i in events if i["kind"] in ("异常", "报警")]),
    ]:
        tab(
            name,
            headers,
            ([e["t"], e["kind"], e["name"], *e["state"]] for e in items),
            [16, 14, 60],
        )
    tab(
        "架次",
        ["序号", "解锁或接入 s", "起飞 s", "降落 s", "上锁或结束 s"],
        (
            [i + 1, *[e.get(k, "") for k in ("start", "takeoff", "land", "end")]]
            for i, e in enumerate(sorties)
        ),
    )
    tab(
        "字段统计",
        [
            "字段",
            "有效样本数",
            "最小",
            "最大",
            "均值",
            "标准差",
            "RMS",
            "峰峰值",
            "剔除样本数",
        ],
        field_stats(source,start,end) if source is not None else stats(root / "samples.csv", doc["origin"], start, end),
        [50],
    )
    params = doc["params"]
    snap = list(params.values())
    tab(
        "任务参数",
        ["名称", *params.keys(), "首末差异"],
        (
            [
                k,
                *[a.get(k, "") for a in snap],
                "变化" if len(snap) > 1 and snap[0].get(k) != snap[-1].get(k) else "",
            ]
            for k in sorted(set().union(*snap))
        ),
        [32],
    )
    if source is not None:
        from tasks import STATE
        summary = metrics(source,start,end)
        tab("飞行统计",["指标","数值"], [("记录起点 s",start),("记录终点 s",end),
            ("空中时长 s",sum(air) if air else None),*summary.items()], [56,24])
        fields = [k for k in STATE if k in source.catalog]
        if fields:
            import numpy as np
            step = max(0.5,(end-start)/5000)
            tab("状态历史",["时间 s",*fields],
                ([float(t), *[value(source,k,t) for k in fields]]
                 for t in np.r_[np.arange(start,end,step),end]))
    elif (root / "status.csv").exists():
        with (root / "status.csv").open(encoding="utf8", newline="") as f:
            rows = csv.reader(f)
            head = next(rows, ["时间 s"])
            tab(
                "状态历史",
                head,
                (
                    [float(x) if x else None for x in row]
                    for row in rows
                    if len(row) == len(head) and start <= float(row[0]) <= end
                ),
            )
    tab("测试资料", ["项目", "完整内容"], info.items(), [24, 90])
    tmp = dst.with_suffix(".partial.xlsx")
    wb.save(tmp)
    tmp.replace(dst)

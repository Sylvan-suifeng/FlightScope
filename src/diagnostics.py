"""Read-only state strip. Extra subscriptions are limited to the active view."""

import math

HEIGHT = "height_reference_status."
STATUS = "height_conversion."
PAGES = {
    "高度与有效性": (
        HEIGHT,
        "valid origin_version fusion_mask fusion_valid reset_count custom frozen",
    ),
    "高度目标与保护": (
        STATUS,
        "height_mask type_mask protection fault action_id instance",
    ),
    "板外运动链路": (
        STATUS,
        "height_mask type_mask protection fault action_id instance",
    ),
}


def keys(page):
    prefix, names = PAGES.get(page, ("", ""))
    return [prefix + k for k in names.split()]


def render(source, t, page):
    prefix = PAGES[page][0]

    def val(field):
        k = prefix + field
        stamps, _ = source.pair(k)
        i = stamps.searchsorted(t, side="right") - 1
        if i < 0 or t - stamps[i] > 0.5:
            return None
        x = source.value(k, t)
        return int(x) if math.isfinite(x) else None

    def label(field, words):
        n = val(field)
        if n is None:
            return "—"
        options = words.split() if isinstance(words, str) else words
        if n == 255:
            return "空闲"
        return options[n] if 0 <= n < len(options) else str(n)

    def mask(field, pairs):
        n = val(field)
        return "—" if n is None else " / ".join(k for b, k in pairs if b & n) or "无"

    if prefix == HEIGHT:
        fusion = (
            mask("fusion_mask", [(1, "气压"), (2, "GNSS"), (4, "测距"), (8, "视觉")])
            if val("fusion_valid") == 1
            else "—"
        )
        return [
            "有效  "
            + mask(
                "valid",
                [
                    (1, "Z"),
                    (2, "Home"),
                    (4, "起飞"),
                    (8, "工作"),
                    (32, "离地"),
                    (128, "海拔"),
                ],
            ),
            "融合  " + fusion,
            "工作点  "
            + label("custom", "自动 自定")
            + " · "
            + label("frozen", "预备 已锁定"),
            f"版本 {val('origin_version')}   Z 重置 {val('reset_count')}",
        ]
    return [
        "参考  "
        + mask(
            "height_mask",
            [
                (1, "本地"),
                (2, "Home"),
                (4, "起飞"),
                (8, "工作"),
                (16, "固定"),
                (32, "连续离地"),
                (64, "增量"),
                (128, "海拔"),
                (256, "机体"),
                (512, "起落架"),
            ],
        ),
        "状态  " + label("fault", "正常 参数无效 动作冲突 参考缺测"),
        f"实例 {val('instance')} · 掩码 {val('type_mask')} · 动作 {val('action_id')}",
        "保护  " + label("protection", "无 预警 限制下降 恢复净空 缺测保持")
        if val("fault") != 3 or val("protection") == 4
        else "拒绝目标",
    ]

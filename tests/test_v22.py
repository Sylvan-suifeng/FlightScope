"""Regression checks for the 2.2 telemetry and height fixes. No hardware."""

import os, sys, csv, tempfile, math, json
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    os.environ.update(QT_QPA_PLATFORM="offscreen", FLIGHTSCOPE_HOME=td)
    from main import Main, W
    from data import (
        Source,
        AGL_TARGET,
        CONVERSION_MODE,
        CONVERSION_OP,
        CONVERSION_INPUT,
        load,
    )
    from report import stats
    from connections import profiles
    from link import append

    app = W.QApplication([])
    m = Main()
    templates = Path(__file__).resolve().parents[1] / "templates"
    for name in ("高度目标与保护", "高度重置核验"):
        external = json.loads((templates / f"{name}.json").read_text("utf8"))
        assert external["plots"] == m.forms[name]
    m.timer.stop()
    m.show()
    app.processEvents()
    assert profiles(root)["items"]["本地仿真 SITL"]["host"] == "127.0.0.1"
    m.apply_template("高度目标与保护")
    m.seek(10)
    m.tick()
    for key in (
        CONVERSION_INPUT,
        CONVERSION_MODE,
        CONVERSION_OP,
        "height_reference_status.valid",
    ):
        assert key in m.requests, key
    assert m.s.value(AGL_TARGET, 10) == 3
    assert np.isnan(m.s.value("height_reference_status.agl", 13))
    assert m.s.value("height_conversion.protection", 17) == 0
    src = Source("test")
    key = "height_reference_status.work_z"
    flag = "height_reference_status.valid"
    fields = [key, flag, CONVERSION_OP, CONVERSION_INPUT, CONVERSION_MODE]
    src.live = True
    src.wire = {k: "0:0:0" for k in fields}
    src.catalog = dict.fromkeys(fields, "float")
    m.use(src)
    m.alarms = {key: [349, 365], CONVERSION_INPUT: [-5, -1]}
    rows = []
    for n, (v, mask, op, cmd, mode) in enumerate(
        [(360, 255, 0, -3, 32), (1000, 0, 2, 0, 0), (350, 255, 0, -4, 8)]
    ):
        batch = [
            (1000000 + n * 20000, k, vv)
            for k, vv in zip(fields, [v, mask, op, cmd, mode])
        ]
        append(src, batch, 60)
        m.consume(batch)
        rows.extend(batch)
    assert not m.events, m.events
    assert np.allclose(src.observed(key, 0, 0.1)[1], [360, np.nan, 350], equal_nan=True)
    assert np.allclose(
        src.observed(CONVERSION_INPUT, 0, 0.1)[1], [-3, np.nan, -4], equal_nan=True
    )
    assert np.allclose(
        src.observed(AGL_TARGET, 0, 0.1)[1], [3, np.nan, np.nan], equal_nan=True
    )
    # Missing or non-finite flags must never be interpreted as zero-operation commands.
    rows.extend(
        [
            (1060000, key, 900),
            (1060000, CONVERSION_OP, math.nan),
            (1060000, CONVERSION_INPUT, 0),
        ]
    )
    path = root / "samples.csv"
    with path.open("w", newline="") as out:
        w = csv.writer(out)
        w.writerow(("timestamp_us", "key", "value"))
        w.writerows(sorted(rows, key=lambda x: x[1]))
    s = load(path)
    d = {row[0]: row for row in stats(path, 1000000, 0, 2)}
    assert d[key][1] == 2 and d[key][4] == 355 and d[key][-1] == 2
    assert d[CONVERSION_INPUT][4] == -3.5 and d[CONVERSION_INPUT][-1] == 2
    assert d[AGL_TARGET][4] == 3
    assert np.nanmean(s.observed(key, 0, 1)[1]) == d[key][4]
    batch = [(1080000, key, 400), (1080000, flag, 8)]
    append(src, batch, 60)
    m.consume(batch)
    assert len(m.events) == 1 and m.events[0]["kind"] == "报警"
    m.close()
    print(
        "PASS V2.2 flags, invalid / edit exclusion, derived AGL, alarm, statistics, replay, SITL profile"
    )

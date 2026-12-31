"""Exercise the same Qt controls and playback loop in a packaged, non-visible window."""

import sys
import time
import traceback
from pathlib import Path
from PySide6 import QtCore as C
from runtime_watch import watch_ui


def exercise(app, main, report: Path):
    names = ("全景", "跟随", "俯视", "侧视")
    scene = main.flight.scene
    main.setAttribute(C.Qt.WA_DontShowOnScreen)
    main.resize(1520, 940)
    main.show()
    main.seek(75)
    gaps = []
    last = time.perf_counter()
    count = 0
    draws = []
    frames = 0
    draw = scene.draw

    def traced(painter):
        nonlocal frames
        start = time.perf_counter()
        draw(painter)
        draws.append(time.perf_counter()-start)
        frames += 1

    scene.draw = traced

    def advance():
        nonlocal last, count
        now = time.perf_counter()
        if count:
            gaps.append(now - last)
        last = now
        try:
            if count == 80:
                if frames < 20 or max(gaps) > 2:
                    raise RuntimeError(f"UI stalled: frames={frames}, max={max(gaps)}, step={gaps.index(max(gaps))}, draw_max={max(draws,default=0)}")
                report.write_text(
                    f"PASS {count} camera changes, {frames} draws, "
                    f"max draw {max(draws)*1000:.1f} ms, step {gaps.index(max(gaps))}, "
                    f"max callback interval {max(gaps) * 1000:.1f} ms, Qt {app.platformName()}\n",
                    "utf8",
                )
                main.close()
                app.quit()
                return
            name = names[count % len(names)]
            main.flight.camera_buttons[name].click()
            if scene.camera != name:
                raise RuntimeError(f"view mismatch at {count}")
            if count in (16, 52):
                main.flight.toggle()
            if count == 24:
                main.set_play(False)
                main.seek(116)
            if count == 36:
                main.set_play(True)
            if count == 48:
                main.seek(8)
            count += 1
            C.QTimer.singleShot(55, advance)
        except Exception:
            report.write_text(traceback.format_exc(), "utf8")
            app.exit(1)

    with watch_ui(report.parent, app,timeout=3):
        C.QTimer.singleShot(180, advance)
        sys.exit(app.exec())

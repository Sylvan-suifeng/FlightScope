"""Local traceback log for a stalled Qt event loop. No telemetry payloads."""

import faulthandler
import os
import sys
import time
import traceback
from contextlib import contextmanager
from PySide6.QtCore import QTimer


@contextmanager
def watch_ui(folder, app, timeout=8):
    path = folder / "FlightScope-diagnostic.log"
    try:
        if path.is_file() and path.stat().st_size > 2_000_000:
            path.replace(folder / "FlightScope-previous.log")
        log = path.open("a", encoding="utf-8", buffering=1)
    except OSError:
        yield
        return
    previous = sys.excepthook

    def error(kind, value, tb):
        print(time.strftime("%Y-%m-%d %H:%M:%S"), file=log)
        traceback.print_exception(kind, value, tb, file=log)
        if sys.stderr is not None:
            previous(kind, value, tb)

    def arm():
        faulthandler.dump_traceback_later(timeout, repeat=False, file=log)

    with log:
        print(
            time.strftime("%Y-%m-%d %H:%M:%S"),
            "FlightScope 2.0.1",
            app.platformName(),
            "pid",
            os.getpid(),
            file=log,
        )
        sys.excepthook = error
        enabled = faulthandler.is_enabled()
        if not enabled:
            faulthandler.enable(file=log)
        timer = QTimer()
        timer.timeout.connect(arm)
        timer.start(1500)
        arm()
        try:
            yield
        finally:
            timer.stop()
            faulthandler.cancel_dump_traceback_later()
            if not enabled:
                faulthandler.disable()
            sys.excepthook = previous
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "event loop stopped", file=log)

"""Native Editor seek-to-paint benchmark. Run hardware.py once for the fixtures."""

import argparse
import json
from pathlib import Path
from math import ceil
from statistics import median
import tempfile
import time

import psutil
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication
from app import Editor
from core import probe
import workspace

clock = time.perf_counter


class MeasuredMonitor(workspace.Monitor):
    pending = None

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.pending is not None and self.img is not None:
            self.pending.append(clock())
            self.pending = None


def wait(predicate, limit=15000):
    if predicate():
        return
    loop = QEventLoop()
    timer = QTimer()
    timer.setTimerType(Qt.PreciseTimer)
    timer.timeout.connect(lambda: loop.quit() if predicate() else None)
    timer.start(2)
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(limit)
    loop.exec()
    if not predicate():
        raise TimeoutError("Editor did not reach expected state")


def measure(w, positions):
    samples = []
    for frame in positions:
        # Never count an incidental repaint of the previous frame.
        w.view.img = None
        painted = []
        w.view.pending = painted
        before = clock()
        w.seek(frame)
        wait(lambda: bool(painted))
        assert w.f == frame and w.currentKey in w.ram
        samples.append((painted[0] - before) * 1000)
    return {
        "median_ms": round(median(samples), 2),
        "p95_ms": round(sorted(samples)[ceil(0.95 * len(samples)) - 1], 2),
    }


def run(w, h, fps, tracks):
    src = probe(f".lab/{h}-{fps}.mp4")
    assert src["total"] == 120
    w.proxy.setChecked(False)
    w.d = [
        dict(
            src,
            track=i,
            scale=100 - 10 * i,
            opacity=80 if i else 100,
            fx=[] if i else ["增亮", "柔焦"],
            gain=0,
        )
        for i in range(tracks)
    ]
    w.saved = w.d
    w.refresh()
    w.seek(0)
    w.timer.stop()
    w.preview.prefetch.stop()
    wait(lambda: not w.jobs)
    events = []
    w.preview.frame.connect(lambda index, img: events.append((index, clock())))
    proc = psutil.Process()
    before = clock()
    w.play()
    wait(lambda: not w.playing, 60000)
    assert events and events[-1][0] == 119, w.statusBar().currentMessage()
    elapsed = events[-1][1] - events[0][1]
    report = dict(
        source_h=h,
        source_fps=fps,
        tracks=tracks,
        preview_h=w.res.currentData(),
        first_ms=round(1000 * (events[0][1] - before), 2),
        shown=len(events),
        fps=round((len(events) - 1) / elapsed, 2),
        dropped=120 - len(events),
        gap_max_ms=round(
            1000 * max(b[1] - a[1] for a, b in zip(events, events[1:])), 2
        ),
        rss_mib=round(proc.memory_info().rss / 2**20, 1),
        ram_frames=len(w.ram),
    )
    report["backseek"] = measure(w, [(i * 43 + 31) % 120 for i in range(30)])
    w.ram.clear()
    report["disk"] = measure(w, [(i * 43 + 31) % 120 for i in range(30)])
    w.ram.clear()
    report["step_back"] = measure(w, range(90, 60, -1))
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--quick", action="store_true", help="1080p30, three tracks only"
    )
    opts = parser.parse_args()
    app = QApplication([])
    app.setStyle("Fusion")
    workspace.Monitor = MeasuredMonitor
    for h, fps in [(1080, 24), (1080, 30), (1080, 60), (2160, 30)]:
        for tracks in (1, 3, 5):
            if opts.quick and (h, fps, tracks) != (1080, 30, 3):
                continue
            with tempfile.TemporaryDirectory() as tmp:
                w = Editor(tmp)
                try:
                    w.resize(1366, 768)
                    w.show()
                    app.processEvents()
                    print(json.dumps(run(w, h, fps, tracks)), flush=True)
                finally:
                    w.saved = w.d
                    w.close()
                    w.deleteLater()
                    app.processEvents()


if __name__ == "__main__":
    main()

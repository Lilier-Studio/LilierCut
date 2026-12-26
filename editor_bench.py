"""Measure images delivered to the actual workspace, including prefetch."""

import json, tempfile, sys, time
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEventLoop, QTimer
from app import Editor
from core import probe

app = QApplication([])


def spin(stop, limit):
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: loop.quit() if stop() else None)
    timer.start(10)
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(limit)
    loop.exec()
    if not stop():
        raise RuntimeError("Timeout " + w.statusBar().currentMessage())


with tempfile.TemporaryDirectory() as root:
    for h in [1080, 2160]:
        for tracks in [1, 3, 5]:
            w = Editor(root)
            w.show()
            c = probe(f".lab/{h}-30.mp4")
            w.d = [
                dict(
                    c,
                    track=i,
                    scale=100 - i * 10,
                    opacity=80 if i else 100,
                    fx=[] if i else ["增亮", "柔焦"],
                )
                for i in range(tracks)
            ]
            w.saved = w.d
            if hasattr(w, "proxy"):
                w.proxy.setChecked("--proxy" in sys.argv)
            w.refresh()
            w.seek(0)
            if "--proxy" in sys.argv and h > 1080:
                spin(lambda: bool(w.proxies), 30000)
                w.preview.ready.clear()
                w.preview.total_size = 0
                w.preview.cancel_pending()
                w.ram.clear()
            samples = []
            w.preview.frame.connect(
                lambda i, img: samples.append((i, time.perf_counter()))
            )
            for mode in ["cold", "hot"]:
                samples.clear()
                t = time.perf_counter()
                w.play()
                spin(lambda: not w.playing, 45000)
                if not samples:
                    raise RuntimeError(w.statusBar().currentMessage())
                elapsed = samples[-1][1] - samples[0][1]
                result = dict(
                    height=h,
                    tracks=tracks,
                    mode=mode,
                    proxy="--proxy" in sys.argv and h > 1080,
                    first_ms=round((samples[0][1] - t) * 1000),
                    received=len(samples),
                    fps=round((len(samples) - 1) / elapsed, 2),
                    max_gap_ms=round(
                        max(b[1] - a[1] for a, b in zip(samples, samples[1:])) * 1000
                    ),
                )
                print(json.dumps(result), flush=True)
                assert samples[-1][0] == 119
            w.close()

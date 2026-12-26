"""Real Qt editor scrub latency against hardware.py synthetic UHD fixture."""

import tempfile, sys, json, time, argparse
from pathlib import Path
from PySide6.QtCore import QTimer, Qt, QEventLoop, QPoint
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from bench_seek import wait, measure, MeasuredMonitor
import workspace, core
from app import Editor
from preview import extract_range

clock = time.perf_counter


class Screen(MeasuredMonitor):
    active = False

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.active and self.img is not None:
            key = self.img.cacheKey()
            if not self.present or self.present[-1][0] != key:
                self.present.append((key, clock()))


def scrub(w):
    w.ram.clear()
    w.view.img = None
    w.view.present = []
    w.view.active = True
    t = QTimer()
    t.setTimerType(Qt.PreciseTimer)
    loop = QEventLoop()
    at = []
    targets = list(range(0, 120, 2)) + list(range(119, 0, -2))

    def move():
        at.append(clock())
        w.seek(targets[len(at) - 1])
        if len(at) == len(targets):
            t.stop()
            loop.quit()

    t.timeout.connect(move)
    t.start(12)
    loop.exec()
    wait(
        lambda: (
            w.currentKey in w.ram
            and w.view.img is not None
            and w.view.present
            and w.view.present[-1][0] == w.ram[w.currentKey].cacheKey()
        ),
        20000,
    )
    w.view.active = False
    p = [v for _, v in w.view.present]
    return dict(
        moves=len(at),
        during=sum(v < at[-1] for v in p),
        ms=round((at[-1] - at[0]) * 1000),
        last_ms=round(1000 * (p[-1] - at[-1]), 1),
        first_ms=round(1000 * (p[0] - at[0]), 1),
        max_gap_ms=round(max(b - a for a, b in zip([at[0]] + p, p)) * 1000, 1),
    )


def run():
    src = core.probe(".lab/2160-30.mp4")
    assert src["total"] == 120
    result = {}
    with tempfile.TemporaryDirectory() as tmp:
        w = Editor(tmp)
        try:
            w.setFixedSize(1400, 880)
            w.show()
            w.res.setCurrentIndex(w.res.findData(720))
            QTest.qWait(180)
            start = clock()
            w.replace([src], None, [src])
            wait(lambda: w.view.img is not None)
            result["import_first_ms"] = round((clock() - start) * 1000)
            wait(lambda: not w.proxies.pending, 60000)
            result["proxy_ready_ms"] = round((clock() - start) * 1000)
            result["using_proxy"] = w.proxies.document()[0]["path"] != src["path"]
            wait(lambda: "view" not in w.jobs)
            result["plain_scrub"] = scrub(w)
            w.ram.clear()
            print(result, flush=True)
            try:
                result["random_plain"] = measure(
                    w, [i * 37 % 120 for i in range(1, 13)]
                )
            except TimeoutError:
                result["plain_timeout"] = w.f
                print(
                    w.f,
                    w.jobs,
                    w.timer.isActive(),
                    w.statusBar().currentMessage(),
                    w.currentKey in w.ram,
                    w.view.img,
                    flush=True,
                )
            w.apply("set", opacity=99)
            w.seek(0)
            w.preview.prefetch.stop()
            w.timer.stop()
            before = clock()
            w.play()
            wait(lambda: not w.playing, 60000)
            assert len(w.preview.ready) >= 2
            result["cache_play_ms"] = round((clock() - before) * 1000)
            result["shown"] = w.preview.shown
            result["dropped"] = w.preview.late
            result["disk_scrub"] = scrub(w)
            w.ram.clear()
            pos = [i * 37 % 120 for i in range(1, 25)]
            result["random_disk"] = measure(w, pos)
            result["ram"] = measure(w, pos)
            result["disk_mib"] = round(w.preview.total_size / 2**20, 1)
        finally:
            w.saved = w.d
            w.close()
    return result


def long_run(fixture):
    """Measure a 3940-frame synthetic UHD clip with native mouse events."""
    src = core.probe(str(fixture))
    assert src["total"] == 3940
    report = {}
    with tempfile.TemporaryDirectory() as tmp:
        w = Editor(tmp)
        try:
            w.setFixedSize(1400, 880)
            w.show()
            w.res.setCurrentIndex(w.res.findData(720))
            QTest.qWait(150)
            now = clock()
            w.replace([src], None, [src])
            w.fit()
            wait(lambda: w.view.img is not None)
            report["first_ms"] = round((clock() - now) * 1000)
            report["before_ready"] = scrub(w)
            wait(lambda: not w.proxies.pending, 150000)
            report["proxy_ready_s"] = round(clock() - now, 2)
            proxy = w.proxies.document()[0]["path"]
            assert proxy != src["path"], w.statusBar().currentMessage()
            report["proxy_mib"] = round(Path(proxy).stat().st_size / 2**20, 1)
            print(report, flush=True)
            w.ram.clear()
            pts = [(i * 727 + 89) % 3940 for i in range(36)] + [3939, 580, 0, 3587]
            report["jump_40"] = measure(w, pts)
            report["scrub"] = scrub(w)
            w.fit()
            QTest.qWait(120)
            w.ram.clear()
            w.view.present = []
            w.view.active = True
            w.view.img = None
            start = clock()

            def pt(f):
                return QPoint(w.line.x(f), 19)

            QTest.mousePress(w.line, Qt.LeftButton, pos=pt(1))
            assert w.line.drag[0] == "seek"
            for step in range(1, 121):
                here = pt(step * 32)
                QTest.mouseMove(w.line, here)
                QTest.qWait(12)
            released = clock()
            QTest.mouseRelease(w.line, Qt.LeftButton, pos=here)
            idx = w.line.frame(here.x())
            assert w.f == idx, (w.f, idx)
            wait(
                lambda: (
                    w.currentKey in w.ram
                    and w.view.present
                    and w.view.present[-1][0] == w.ram[w.currentKey].cacheKey()
                )
            )
            w.view.active = False
            paints = [p for _, p in w.view.present]
            report["ruler"] = dict(
                duration_ms=round((released - start) * 1000),
                moves=120,
                painted=sum(p < released for p in paints),
                target=idx,
                release_ms=max(0, round((paints[-1] - released) * 1000, 1)),
                max_gap_ms=round(
                    1000 * max(b - a for a, b in zip([start] + paints, paints)), 1
                ),
            )
            assert w.view.img == extract_range(proxy, idx, idx)[idx], idx
            print(report, flush=True)
            count = 0
            for idx in (
                0,
                1,
                13,
                14,
                15,
                58,
                59,
                60,
                61,
                74,
                580,
                1200,
                3729,
                3937,
                3938,
                3939,
            ):
                w.seek(idx)
                wait(
                    lambda: w.currentKey in w.ram and w.view.img == w.ram[w.currentKey]
                )
                assert w.view.img == extract_range(proxy, idx, idx)[idx], idx
                count += 1
            report["verified_frames"] = count
            report["original_export"] = src["path"] in core.export_args(
                w.d, Path(tmp) / "test.mp4", 720
            )
            assert report["original_export"]
        finally:
            w.saved = w.d
            w.close()

    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", type=Path)
    parser.add_argument("--long", type=Path, metavar="SYNTHETIC_3940_MP4")
    args = parser.parse_args()
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    workspace.Monitor = Screen
    result = long_run(args.long) if args.long else run()
    raw = json.dumps(result, indent=2)
    print(raw)
    if args.output:
        args.output.write_text(raw, encoding="utf8")

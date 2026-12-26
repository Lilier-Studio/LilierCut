"""0.3.15 native, project and synthetic AV regression."""

import json
import os
from pathlib import Path
import subprocess as sp
import unittest
from unittest.mock import patch
import av

from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QComboBox, QMessageBox
import canvas
import core
from core import edit
import dialogue
import frei0r_host as host
from frei0r_ui import open_filter
import preview
import retime
from basics_ui import choose_canvas, open_time, open_captions
from point_editor import PointEditor
from bench_seek import wait
from test_v031 import EditorFixture
from test_v039 import still, rgb
from test_workspace import capture, hover
from timeline import RULER, tc

POINTS = [
    [0, 100, 100, 80],
    [250, 50, 50, 50],
    [650, 220, 180, 260],
    [1000, 100, 100, 100],
]
MASK = dict(
    type="path", points=[[80, 80], [900, 80], [500, 920]], invert=False, feather=0
)


class Studio(EditorFixture, unittest.TestCase):
    def video(self, fps=25):
        return edit(edit([], "aspect", fps=fps), "add", path=self.clip["path"])

    def window(self, doc):
        w = super().window(doc)
        w.setFixedSize(*map(int, os.getenv("STUDIO_SIZE", "1366x768").split("x")))
        w.fit()
        QTest.qWait(150)
        return w

    def shot(self, w, name, widget=None):
        QTest.qWait(130)
        capture(widget or w, f"studio-{w.width()}-{w.devicePixelRatio()}-{name}")

    def roundtrip(self, d):
        raw = json.loads(json.dumps(core.pack(d)))
        self.assertEqual(raw["version"], 12)
        self.assertEqual(core.check(core.unpack(raw)), d)

    def test_rates(self):
        for rate in canvas.RATES:
            with self.subTest(rate=rate):
                d = self.video(rate)
                self.assertEqual(core.duration(d), rate * 5)
                self.assertTrue(tc(rate + 1, d).startswith("00:00:01:"))
                if rate != 30:
                    self.roundtrip(d)
                d = edit(d, "fade", incoming=5, outgoing=3)
                out = self.root / f"{rate}.mkv"
                sp.run(core.command(d, out, 180, rate, rate, preview=True), check=True)
                with av.open(str(out)) as file:
                    self.assertEqual(file.streams.video[0].average_rate, rate)
                frames = list(preview.decode(out, 0, rate, rate))
                self.assertEqual(len(frames), rate)
                self.assertEqual(sum(len(buf) for _, buf in frames), 48000 * 4)
                self.assertIn(
                    rate - 1, preview.extract_range(out, rate - 1, rate - 1, rate)
                )
                pcm = sp.check_output(core.command(d, "-", count=rate, audition=True))
                self.assertEqual(len(pcm), 192000)
                srt = self.root / f"{rate}.srt"
                cue = dialogue.Cue(rate + 1, 2 * rate - 1, "两行\n字幕")
                dialogue.write_srt(srt, [cue], rate)
                self.assertEqual(dialogue.read_srt(srt, d[0], False, rate), [cue])

    def test_mixed_seek(self):
        # A 30 fps synthetic clip must resolve to the same image whether seeking or rolling.
        for rate in (24, 25, 48, 50, 60, 120):
            d = self.video(rate)
            start = rate + 1

            def run(pos, n):
                return sp.check_output(
                    core.command(d, "-", 270, pos, n, loop_frames=True)
                )

            pixels = 480 * 270 * 3
            seq = run(rate - 4, 10)
            self.assertEqual(run(start, 1), seq[5 * pixels : 6 * pixels])
            self.assertEqual(run(start + 2, 1), seq[7 * pixels : 8 * pixels])

    def test_timing_limits(self):
        for fps in (0, 29.97, True, 31, "30"):
            with self.assertRaises(ValueError):
                edit([], "aspect", fps=fps)
        with self.assertRaises(ValueError):
            edit(self.video(), "aspect", fps=60)
        self.assertEqual(canvas.rate(core.unpack([self.clip])), 30)

    def test_lane_render(self):
        d = self.video()
        a = edit(d, "captions", rows=[[10, 30, "第一行"]])
        b = edit(
            a, "captions", lane=1, rows=[[10, 18, "第二行"]], style=[75, "yellow", 30]
        )
        c = edit(b, "captions", lane=2, rows=[[10, 30, "第三行"]])
        d4 = edit(c, "captions", lane=3, rows=[[10, 30, "第四行"]])
        self.roundtrip(d4)
        self.assertNotEqual(still(a, 12), still(b, 12))
        self.assertEqual(still(a, 20), still(b, 20))

        def key(doc, at):
            return preview.key_for(doc, at, 1, 180, preview.versions_for(doc))

        self.assertNotEqual(key(a, 12), key(b, 12))
        self.assertEqual(key(a, 20), key(b, 20))
        self.assertEqual(edit(b, "captions", lane=1, remove=True), a)
        for lane in (4, True, -1, 9):
            with self.assertRaises(ValueError):
                edit(d4, "captions", lane=lane, rows=[])
        with self.assertRaises(ValueError):
            edit(b, "captions", lane=1, rows=[[0, 8, "ok"], [1, 3, "overlap"]])

    def test_curve_clock(self):
        d = self.video()
        c = edit(d, "ramp", points=POINTS)
        self.roundtrip(c)
        cuts = list(retime.sections(c[0]["ramp"]))
        self.assertLessEqual(len(cuts), 48)
        self.assertEqual(sum(x[3] for x in cuts), 125)
        self.assertEqual(core.source_tick(c[0], core.duration(c)), 12500)
        self.assertEqual(edit(c, "speed", value=100), d)
        part = edit(c, "split", frame=31)
        self.assertEqual(core.source_tick(c[0], 31), core.source_tick(part[1]))
        self.assertEqual(still(c, 31), still(part, 31))
        out = self.root / "curve.mkv"
        args = core.command(c, out, 180, preview=True)
        sp.run(core.graph_args(args, self.root / "curve.ffgraph"), check=True)
        with av.open(str(out)) as file:
            self.assertEqual(sum(1 for f in file.decode(video=0)), core.duration(c))
        with av.open(str(out)) as file:
            self.assertEqual(
                sum(f.samples for f in file.decode(audio=0)), core.duration(c) * 1920
            )
        for pts in ([], POINTS[1:], POINTS[::-1], POINTS[:1] + [[1000, 100, 0, 40]]):
            with self.assertRaises(ValueError):
                edit(d, "ramp", points=pts)

    def test_path_pixels(self):
        d = edit(
            [],
            "layer",
            kind="shape",
            width=100,
            height=100,
            track=0,
            start=0,
            length=30,
            color="#FFFFFF",
        )
        z = edit(d, "matte", value=MASK)
        self.roundtrip(z)
        for invert in (False, True):
            p = edit(d, "matte", value=dict(MASK, invert=invert, feather=10))
            frame = still(p, 5)
            self.assertEqual(rgb(frame, 160, 90)[0] > 200, not invert)
            self.assertEqual(rgb(frame, 8, 155)[0] > 200, invert)
        for points in (
            [],
            [[0, 0]] * 3,
            [[1, 2], [2, 4], [3, 6]],
            [[1, 2], [0, 1], [True, 1]],
        ):
            with self.assertRaises(ValueError):
                edit(z, "matte", value=dict(MASK, points=points))

    def test_untrusted(self):
        d = self.video()
        p = edit(d, "frei0r", value=dict(sha256="a" * 64, params=[0.5]))
        self.roundtrip(p)
        with self.assertRaisesRegex(ValueError, "授权"):
            core.command(p, "-", 180, count=1)
        self.assertEqual(edit(p, "frei0r", value=None), d)
        for value in (
            dict(sha256="a" * 64, params=[";movie=foo"]),
            dict(sha256="../bad", params=[]),
        ):
            with self.assertRaises(ValueError):
                edit(d, "frei0r", value=value)
        with self.assertRaises(ValueError):
            host.identify(self.clip["path"])

    def test_gui_lanes(self):
        w = self.window([])
        dlg = choose_canvas(w)
        dlg.rate.setCurrentIndex(dlg.rate.findData(25))
        self.shot(w, "rate", dlg)
        dlg.applyBtn.click()
        self.assertEqual(w.d.fps, 25)
        w.add(self.clip["path"])
        self.assertFalse(w.direct())
        w.fit()
        w.seek(12)
        dlg = choose_canvas(w)
        self.assertFalse(dlg.rate.isEnabled())
        QTest.keyClick(dlg, Qt.Key_Escape)
        for lane in (0, 1):
            dlg = open_captions(w)
            dlg.tracks.setCurrentIndex(lane)
            dlg.new()
            dlg.body.setPlainText(("夜风吹过码头", "海辺の夜風")[lane])
            wait(lambda: dlg.image.pixmap() and not dlg.image.pixmap().isNull(), 5000)
            self.shot(w, f"cc{lane + 1}", dlg)
            QTest.mouseClick(dlg.applyBtn, Qt.LeftButton)
        w.fit()
        self.assertEqual(w.line.track_top, RULER + 52)
        wait(lambda: w.currentKey in w.ram, 6000)
        from PySide6.QtGui import QImage

        expected = QImage.fromData(
            sp.check_output(core.command(w.d, "-", w.preview.h, w.f, 1))
        )
        self.assertEqual(w.view.img, expected)
        self.shot(w, "tracks")
        line = w.line
        pt = QPoint(line.x(22), RULER + 39)
        end = QPoint(line.x(28), pt.y())
        QTest.mousePress(line, Qt.LeftButton, Qt.AltModifier, pt)
        QTest.mouseMove(line, end)
        QTest.mouseRelease(line, Qt.LeftButton, Qt.AltModifier, end)
        self.assertEqual(canvas.captions(w.d, 0)[0][0], 12)
        self.assertEqual(canvas.captions(w.d, 1)[0][0], 18)
        w.history(w.undo, w.redo)
        self.assertEqual(canvas.captions(w.d, 1)[0][0], 12)

    def test_gui_curve(self):
        w = self.window(self.video())
        w.seek(12)
        dlg = open_time(w)
        dlg.mode.setCurrentIndex(dlg.mode.findData("bezier"))
        plot = dlg.curve.plot
        QTest.qWait(160)
        q = plot.pos(500, 200).toPoint()
        target = plot.pos(580, 300).toPoint()
        QTest.mousePress(plot, Qt.LeftButton, pos=q)
        QTest.mouseMove(plot, target)
        self.shot(w, "curve-drag", dlg)
        QTest.keyClick(plot, Qt.Key_Escape)
        QTest.mouseRelease(plot, Qt.LeftButton, pos=target)
        self.assertEqual(plot.points[1][:2], [500, 200])
        QTest.mouseClick(plot, Qt.LeftButton, pos=plot.pos(230, 60).toPoint())
        self.assertEqual(len(plot.points), 4)
        dlg.curve.fields[3].setValue(120)
        QTest.keyClick(plot, Qt.Key_Right)
        self.shot(w, "curve", dlg)
        dlg.applyBtn.click()
        self.assertEqual(w.d[0]["ramp"]["points"][1][3], 120)
        w.history(w.undo, w.redo)
        self.assertNotIn("ramp", w.d[0])

    def test_gui_path(self):
        w = self.window(self.video())
        w.seek(12)
        results = []

        def visit():
            dlg = QApplication.activeModalWidget()
            try:
                mode = next(
                    b for b in dlg.findChildren(QComboBox) if b.findData("path") != -1
                )
                mode.setCurrentIndex(mode.findData("path"))
                path = dlg.findChild(PointEditor)
                ok = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                wait(lambda: path.plot.image is not None and ok.isEnabled(), 5000)
                plot = path.plot
                QTest.mouseClick(plot, Qt.LeftButton, pos=plot.pos(550, 570).toPoint())
                QTest.keyClick(plot, Qt.Key_Up)
                wait(ok.isEnabled, 5000)
                self.shot(w, "path", dlg)
                hover(ok)
                QTest.mousePress(ok, Qt.LeftButton)
                self.shot(w, "path-press", dlg)
                QTest.mouseRelease(ok, Qt.LeftButton)
                results.append(True)
            finally:
                if dlg.isVisible():
                    dlg.reject()

        QTimer.singleShot(50, visit)
        w.matteAction.trigger()
        self.assertTrue(results)
        self.assertEqual(len(w.d[0]["matte"]["points"]), 5)
        w.history(w.undo, w.redo)
        self.assertNotIn("matte", w.d[0])

    @unittest.skipUnless(
        os.environ.get("LILIER_TRUST_INVERT0R"), "explicit test DLL required"
    )
    def test_gui_plugin(self):
        path = Path(os.environ["LILIER_TRUST_INVERT0R"])
        digest, _ = host.identify(path)
        with self.assertRaises(ValueError):
            host.enable(path, "0" * 64)
        d = self.video()
        w = self.window(d)
        w.seek(12)
        dlg = open_filter(w)
        with patch(
            "frei0r_ui.QFileDialog.getOpenFileName", return_value=(str(path), "")
        ):

            def answer():
                box = QApplication.activeModalWidget()
                box.button(QMessageBox.Yes).click()

            QTimer.singleShot(120, answer)
            dlg.chooseBtn.click()
        wait(dlg.applyBtn.isEnabled, 6000)
        self.shot(w, "plugin", dlg)
        dlg.applyBtn.click()
        self.assertEqual(w.d[0]["frei0r"]["sha256"], digest)
        a, b = rgb(still(d, 12)), rgb(still(w.d, 12))
        self.assertTrue(all(abs(x + y - 255) < 12 for x, y in zip(a, b)), (a, b))
        out = self.root / "plugin.mp4"
        sp.run(core.export_args(w.d, out, 720, count=10), check=True)
        with av.open(str(out)) as file:
            self.assertEqual(sum(1 for f in file.decode(video=0)), 10)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, d)


if __name__ == "__main__":
    unittest.main()

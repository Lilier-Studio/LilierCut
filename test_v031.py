"""Native interaction and continuous cache tests with disposable fixtures."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog

from app import Editor
from bench_seek import wait
from core import edit, copy_points, keyframes, probe
from preview import decode
from test_workspace import capture


class EditorFixture:
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        src = cls.root / "节奏 · キーフレーム.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=320x180:r=30:d=5",
                "-f",
                "lavfi",
                "-i",
                "sine=f=330:r=48000:d=5",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(src),
            ],
            check=True,
        )
        cls.clip = probe(src)
        d = [dict(cls.clip, length=120)]
        for f, v in [(8, 95), (24, 70), (46, 90), (71, 55), (105, 85)]:
            d = edit(d, "key", channel="scale", frame=f, value=v)
        cls.d = edit(d, "interval", frame=8, mode=[35, 60], channel="scale")

    def window(self, d):
        w = Editor(self.root)
        self.addCleanup(self.cleanup, w)
        w.setFixedSize(1366, 768)
        w.show()
        w.activateWindow()
        w.proxy.setChecked(False)
        w.replace(d, None, d)
        QTest.qWait(100)
        w.fit()
        w.line.setFocus()
        return w

    def cleanup(self, w):
        w.saved = w.d
        w.close()
        w.deleteLater()
        self.app.processEvents()


class Continuation(EditorFixture, unittest.TestCase):
    def test_simultaneous(self):
        group = dict(channel="scale", action="move", frames=[8, 24])
        d = edit(self.d, "key_group", delta=16, **group)
        self.assertEqual(keyframes(d[0]), [24, 40, 46, 71, 105])
        self.assertEqual(d[0]["intervals"]["scale"], {"24": [35, 60]})
        self.assertEqual(self.d[0]["intervals"]["scale"], {"8": [35, 60]})
        for delta in [-9, 22, 96]:
            with self.assertRaises(ValueError):
                edit(self.d, "key_group", delta=delta, **group)
        points = copy_points(self.d[0], "scale", [24, 8])
        with self.assertRaises(ValueError):
            edit(
                self.d,
                "key_group",
                channel="scale",
                action="paste",
                frame=30,
                points=points,
            )
        pasted = edit(
            self.d,
            "key_group",
            channel="scale",
            action="paste",
            frame=31,
            points=points,
        )
        self.assertEqual(pasted[0]["intervals"]["scale"]["31"], [35, 60])
        d = edit(
            self.d,
            "key_group",
            channel="scale",
            action="delete",
            frames=keyframes(self.d[0]),
        )
        self.assertEqual(d[0]["scale"], 95)
        self.assertFalse(keyframes(d[0]))
        self.assertFalse(d[0]["intervals"]["scale"])

    def test_key_ui(self):
        w = self.window(self.d)
        line = w.line
        w.choose_channel("scale")
        w.seek(24)
        wait(lambda: w.currentKey in w.ram and bool(w.waves))
        self.app.processEvents()

        def pt(f):
            return QPoint(line.x(f), line.bounds(w.d[0]).bottom() - 9)

        def drag(a, b, shift=False, escape=False):
            QTest.mousePress(
                line,
                Qt.LeftButton,
                Qt.ShiftModifier if shift else Qt.NoModifier,
                pos=pt(a),
            )
            QTest.mouseMove(line, pt(b))
            if shift:
                capture(line, "box031")
            if escape:
                QTest.keyClick(line, Qt.Key_Escape)
            QTest.mouseRelease(line, Qt.LeftButton, pos=pt(b))

        for expected in ({24}, set()):
            QTest.keyClick(line, Qt.Key_K, Qt.ControlModifier | Qt.AltModifier)
            self.assertEqual(w.keySet, expected)
        drag(4, 50, True, True)
        self.assertFalse(w.keySet)
        drag(4, 50, True)
        self.assertEqual(w.keySet, {8, 24, 46})
        self.assertFalse(w.editBtns[0].isEnabled())
        self.assertTrue(w.keyShift.isVisible())
        QTest.qWait(70)
        capture(w, f"group031-{w.devicePixelRatio()}")

        def popup():
            menu = self.app.activePopupWidget()
            if menu:
                capture(menu, "keyMenu031")
                menu.close()

        QTimer.singleShot(100, popup)
        QTest.mouseClick(line, Qt.RightButton, pos=pt(24))
        self.assertEqual(w.keySet, {8, 24, 46})
        QTest.mouseClick(line, Qt.LeftButton, Qt.ShiftModifier, pos=pt(46))
        self.assertEqual(w.keySet, {8, 24})
        drag(8, 30)
        self.assertEqual(w.d, self.d)
        drag(8, 12, escape=True)
        self.assertEqual(w.d, self.d)
        drag(8, 12)
        self.assertEqual(w.keySet, {12, 28})
        self.assertEqual(w.f, 12)
        QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w.keySet, {8, 24})
        QTest.keyClick(line, Qt.Key_C, Qt.ControlModifier | Qt.AltModifier)
        w.seek(30)
        QTest.keyClick(line, Qt.Key_V, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(w.d, self.d)
        w.seek(32)
        QTest.keyClick(line, Qt.Key_V, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(w.keySet, {32, 48})
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertEqual(keyframes(w.d[0]), [8, 24, 46, 71, 105])
        QTest.keyClick(line, Qt.Key_A, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(len(w.keySet), 5)

        def shift():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, QInputDialog):
                dialog.setIntValue(2)
                dialog.accept()

        QTimer.singleShot(90, shift)
        w.keyShift.trigger()
        self.assertEqual(w.keySet, {10, 26, 48, 73, 107})
        line.lockTrack(0)
        self.assertFalse(w.keySet)
        self.assertFalse(w.selectKeysBtn.isEnabled())
        line.lockTrack(0)
        w.select_all_keys()
        w.choose_channel("motion")
        self.assertFalse(w.keySet)
        self.assertFalse(w.keyShift.isVisible())

    def test_curve_pixels(self):
        import array
        import math
        from core import command, graph_args, export_args, value_at
        import av

        src = self.root / "synchronised.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=white:s=160x90:d=2:r=30",
                "-f",
                "lavfi",
                "-i",
                "sine=r=48000:f=600:d=2",
                "-c:v",
                "ffv1",
                "-c:a",
                "pcm_s16le",
                str(src),
            ],
            check=True,
        )
        d = edit([], "add", path=src)
        for channel in ["opacity", "gain"]:
            for f, v in [(0, 0), (40, 100)]:
                d = edit(d, "key", frame=f, value=v, channel=channel)
            d = edit(d, "interval", frame=0, mode=[60, 98, 8, 45], channel=channel)
        self.assertGreater(value_at(d[0], 20, "gain"), 75)
        p = self.root / "mid.mkv"
        subprocess.run(command(d, p, 180, 7, 45, preview=True), check=True)
        frames = list(decode(p, 0, 45))

        def rms(pcm):
            values = array.array("h", pcm)
            return math.sqrt(sum(x * x for x in values) / len(values))

        peak = rms(frames[-1][1])
        for f in [7, 15, 20, 32, 39, 40, 44]:
            img, pcm = frames[f - 7]
            expected = value_at(d[0], f, "opacity")
            self.assertLess(abs(img.pixelColor(120, 30).red() / 2.55 - expected), 2)
            self.assertLess(abs(rms(pcm) / peak * 100 - expected), 2)
        out = self.root / "curve.mp4"
        subprocess.run(export_args(d, out, 720), check=True)
        with av.open(str(out)) as movie:
            for i, frame in enumerate(movie.decode(video=0)):
                if i in (0, 7, 20, 39, 40, 59):
                    self.assertLess(
                        abs(
                            bytes(frame.planes[0])[0]
                            - (16 + 2.19 * value_at(d[0], i, "opacity"))
                        ),
                        5,
                    )
        self.assertEqual(i, 59)
        graph = self.root / "test.ffgraph"
        for f in range(48):
            d = edit(d, "key", frame=f, channel="scale", value=60 + f)
            if f:
                d = edit(
                    d, "interval", channel="scale", frame=f - 1, mode=[10, 90, 25, 75]
                )
        output = self.root / "dense.mkv"
        args = graph_args(command(d, output, 180, 0, 50, preview=True), graph)
        self.assertTrue(graph.is_file())
        subprocess.run(args, check=True)
        self.assertEqual(len(list(decode(output, 0, 50))), 50)

    def test_cache(self):
        d = [
            dict(
                self.clip,
                track=i,
                path=str(shutil.copyfile(self.clip["path"], self.root / f"cam{i}.mp4")),
                proxy_ok=True,
                length=137,
            )
            for i in range(3)
        ]
        w = self.window(d)
        pv = w.preview
        w.seek(14)
        w.play()
        self.assertTrue(pv.batch)
        self.assertEqual(pv.segment(14)[1:], (0, 15))
        self.assertTrue(w.apply("set", gain=65))
        self.assertFalse(pv.batch)
        self.assertFalse(pv.watch.isActive())
        self.assertFalse(list(Path(w.tmp.name).glob("*.part")))
        w.play()
        wait(lambda: not w.playing, 20000)
        self.assertEqual(w.f, 136, w.statusBar().currentMessage())
        self.assertEqual(len(pv.ready), 10)
        self.assertEqual(pv.segment(136)[1:], (135, 2))
        for k, start, n in pv.windows(0, 137):
            frames = list(decode(pv.path(k), 0, n))
            self.assertEqual(len(frames), n)
            self.assertTrue(any(frames[0][1]))
        w.seek(17)
        wait(lambda: len(w.line.waveLines) == 3)
        w.line.grab()
        old = w.line.waveLines.copy()
        w.seek(18)
        w.line.grab()
        for key, entry in w.line.waveLines.items():
            self.assertIs(entry[2], old[key][2])
        w.zoom(-1)
        w.line.grab()
        self.assertFalse(old.keys() & w.line.waveLines.keys())
        w.apply("set", gain=0)
        w.line.grab()
        self.assertEqual(len(w.line.waveLines), 2)
        w.history(w.undo, w.redo)
        w.line.grab()
        self.assertEqual(len(w.line.waveLines), 3)
        w.replace([d[0], dict(d[1], length=60), dict(d[2], length=60)], None, [])
        self.assertEqual(
            [(start, n) for _, start, n in pv.windows(29, 137)],
            [(15, 15), (30, 15), (45, 15), (60, 60), (120, 17)],
        )


if __name__ == "__main__":
    unittest.main()

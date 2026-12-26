"""0.3 regression checks. Use only synthetic media in temporary projects."""

import array
import json
import subprocess as sp
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDockWidget, QInputDialog

from app import Editor
from core import (
    command,
    edit,
    export_args,
    keyframes,
    probe,
    save,
    source_tick,
    track_count,
    unpack,
    value_at,
)
from preview import decode, key_for, versions_for
from test_workspace import capture, check_palette, check_values
from timeline import tc


class Revision(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.src = cls.root / "朝の列車 · 合成样片.mp4"
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=640x360:r=30:d=5",
                "-f",
                "lavfi",
                "-i",
                "sine=f=440:r=48000:d=5",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(cls.src),
            ],
            check=True,
        )
        cls.d = edit([], "add", path=cls.src)

    def test_tracks(self):
        empty = edit([], "add_track")
        self.assertNotEqual(empty, [])
        path = self.root / "empty.lilier"
        save(path, empty)
        self.assertEqual(track_count(unpack(json.loads(path.read_text()))), 6)
        d = edit(empty, "add", path=self.src, track=5)
        with self.assertRaises(ValueError):
            edit(d, "remove_track")
        d = edit(d, "remove_track", track=0)
        self.assertEqual(d[0]["track"], 4)
        with self.assertRaises(ValueError):
            edit(d, "batch", indices=[0], action="move", tracks=1)
        with self.assertRaises(ValueError):
            edit(self.d, "batch", indices=[0, 0], action="delete")

    def test_speed(self):
        p = self.root / "ramp.mkv"
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "nullsrc=s=128x72:r=30:d=4,geq=lum='20+N*1.7':cb=128:cr=128",
                "-c:v",
                "ffv1",
                str(p),
            ],
            check=True,
        )
        original = edit([], "add", path=p)
        for speed in [25, 75, 125, 200, 400]:
            d = edit(original, "speed", value=speed)
            n = d[0]["length"]
            self.assertEqual(n, (12000 + speed - 1) // speed)
            split = edit(d, "split", frame=7)
            self.assertEqual(source_tick(split[1]), 7 * speed)
            self.assertEqual(
                key_for(d, 7, 12, 144, versions_for(d)),
                key_for(split, 7, 12, 144, versions_for(split)),
            )
            trimmed = edit(d, "trim", left=7)
            self.assertEqual(trimmed[0], split[1])
            q = p.with_name(str(speed) + ".mkv")
            sp.run(command(split, q, 144, preview=True), check=True)
            pix = [img.pixelColor(100, 60).red() for img, _ in decode(q, 0, n)]
            self.assertEqual(len(pix), n)
            for i in [6, 7, 15, n - 1]:
                still = QImage.fromData(sp.check_output(command(d, "-", 144, i, 1)))
                self.assertLessEqual(abs(still.pixelColor(100, 60).red() - pix[i]), 3)
                self.assertLessEqual(abs(pix[i] - (4 + int(i * speed / 100) * 1.98)), 4)
        with self.assertRaises(ValueError):
            edit(edit(self.d, "split", frame=30), "speed", value=50)

    def test_envelopes(self):
        d = edit(self.d, "speed", value=125)
        for k, a, b in [
            ("scale", 40, 95),
            ("angle", -25, 20),
            ("opacity", 100, 0),
            ("gain", 0, 100),
        ]:
            d = edit(d, "key", frame=0, channel=k, value=a)
            d = edit(d, "key", frame=40, channel=k, value=b)
        d = edit(d, "interval", channel="scale", frame=0, mode=[60, 95])
        with self.assertRaises(ValueError):
            edit(d, "interval", channel="scale", frame=0, mode=[100, 101])
        d = edit(d, "curve", channel="opacity", mode="smooth")
        d = edit(d, "curve", channel="gain", mode="hold")
        self.assertEqual(value_at(d[0], 10, "opacity"), 84)
        self.assertEqual(value_at(d[0], 39, "gain"), 0)
        self.assertEqual(value_at(d[0], 40, "gain"), 100)
        d = edit(d, "detach", track=1)
        self.assertFalse(d[0]["audio"])
        self.assertEqual(keyframes(d[1]), [0, 40])
        with self.assertRaises(ValueError):
            edit(edit(d, "set", i=1, start=1), "join", other=1)
        d = edit(d, "relink", path=self.src)
        self.assertEqual(d[1]["kind"], "audio")
        q = self.root / "keys.mkv"
        args = command(d, q, 180, 15, 60, preview=True)
        self.assertEqual(args.count("-i"), 1)
        sp.run(args, check=True)
        frames = list(decode(q, 0, 60))
        self.assertGreater(max(frames[0][0].pixelColor(147, 87).getRgb()[:3]), 35)
        self.assertLess(max(frames[30][0].pixelColor(147, 87).getRgb()[:3]), 7)
        self.assertFalse(any(frames[10][1]))
        self.assertGreater(max(array.array("h", frames[32][1])), 300)
        d = edit(d, "join", other=1)
        self.assertEqual(keyframes(d[0], "gain"), [0, 40])
        with self.assertRaises(ValueError):
            edit(d, "move_key", channel="gain", frame=0, to=40)
        d = edit(d, "move_key", channel="gain", frame=40, to=45)
        self.assertEqual(keyframes(d[0], "gain"), [0, 45])
        d = edit(d, "clear_keys", frame=45, channel="gain")
        self.assertEqual(keyframes(d[0], "gain"), [])
        out = self.root / "export.mp4"
        sp.run(export_args(edit(d, "set", length=46), out, 720), check=True)
        self.assertEqual(probe(out)["total"], 46)

    def test_audio_flash(self):
        p = self.root / "flash.mkv"
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=160x90:d=4:r=30,drawbox=color=white:t=fill:enable='gte(n,60)'",
                "-f",
                "lavfi",
                "-i",
                "sine=f=440:r=48000:d=2,adelay=96000S:all=1",
                "-c:v",
                "ffv1",
                "-c:a",
                "pcm_s16le",
                str(p),
            ],
            check=True,
        )
        pattern = self.root / "flash%d.mkv"
        d = edit(edit([], "add", path=p), "detach", track=1)
        sp.run(
            command(d, pattern, 180, 0, 120, preview=True, segment_frames=60),
            check=True,
        )
        frames = [
            pair
            for j in range(2)
            for pair in decode(self.root / f"flash{j}.mkv", 0, 60)
        ]
        video = next(
            i for i, (pic, _) in enumerate(frames) if pic.pixelColor(80, 60).red() > 180
        )
        audio = next(
            i for i, (_, pcm) in enumerate(frames) if max(array.array("h", pcm)) > 300
        )
        self.assertEqual((video, audio), (60, 60))

    def test_segments(self):
        pattern = self.root / "part%d.mkv"
        sp.run(
            command(self.d, pattern, 180, 0, 120, preview=True, segment_frames=60),
            check=True,
        )
        for j in range(2):
            frames = list(decode(self.root / f"part{j}.mkv", 0, 60))
            self.assertEqual(len(frames), 60)
            self.assertTrue(any(frames[0][1]) and any(frames[-1][1]))

    def test_editor(self):
        app = QApplication.instance() or QApplication([])
        app.setStyle("Fusion")
        w = Editor(self.root)
        self.addCleanup(self.close, w)
        line = w.line
        w.resize(1366, 768)
        w.show()
        w.activateWindow()
        QTest.qWait(130)
        check_palette(w)
        capture(w, "empty03")
        self.assertFalse(w.detachBtn.isEnabled())
        line.setFocus()
        QTest.keyClick(line, Qt.Key_T, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(track_count(w.d), 6)
        self.assertTrue(w.changed())
        self.assertTrue(w.add(str(self.src)))
        self.assertTrue(w.apply("set", track=5))
        self.assertEqual(track_count(w.proxies.document()), 6)
        self.assertTrue(w.apply("set", track=0))
        w.speed.setFocus()
        w.speed.selectAll()
        QTest.keyClicks(w.speed, "125")
        QTest.keyClick(w.speed, Qt.Key_Return)
        self.assertEqual(w.d[0]["length"], 120)
        self.assertTrue(w.detachBtn.isEnabled())
        button = next(
            b for b in w.detachBtn.associatedObjects() if hasattr(b, "isDown")
        )
        QTest.mouseMove(button)
        QTest.qWait(60)
        capture(button.parentWidget().parentWidget(), "hover03")
        QTest.mousePress(button, Qt.LeftButton)
        self.assertTrue(button.isDown())
        capture(button.parentWidget().parentWidget(), "pressed03")
        QTest.mouseRelease(button, Qt.LeftButton, pos=QPoint(-4, -4))
        self.assertEqual(len(w.d), 1)
        line.setFocus()
        QTest.keyClick(line, Qt.Key_D, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(len(w.d), 2)

        def center(i):
            return line.bounds(w.d[i]).center()

        QTest.mouseClick(line, Qt.LeftButton, Qt.ControlModifier, pos=center(1))
        self.assertEqual(w.selection(), {0, 1})
        self.assertFalse(w.speed.isEnabled())
        self.assertFalse(w.resetSpeed.isEnabled())
        self.assertTrue(w.joinBtn.isEnabled())
        line.lockTrack(0)
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertEqual(len(w.d), 2)
        line.lockTrack(0)
        start = center(1)
        end = start + QPoint(40, -line.row)
        QTest.mousePress(line, Qt.LeftButton, pos=start)
        QTest.mouseMove(line, end)
        self.assertEqual(len(line.ghosts), 2)
        capture(w, "group03")
        QTest.mouseRelease(line, Qt.LeftButton, pos=end)
        self.assertEqual([(c["track"], c["start"]) for c in w.d], [(1, 20), (2, 20)])
        QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual([c["track"] for c in w.d], [0, 1])
        QTest.keyClick(line, Qt.Key_D, Qt.ControlModifier)
        self.assertEqual(len(w.d), 4)
        QTest.keyClick(line, Qt.Key_A, Qt.ControlModifier)
        self.assertEqual(len(w.selection()), 4)
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertFalse(w.d)
        for _ in range(2):
            QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
        w.joinBtn.trigger()
        self.assertEqual(len(w.d), 1)
        w.choose_channel("scale")
        w.seek(0)
        QTest.mouseClick(w.keyButtons["scale"], Qt.LeftButton)
        w.seek(60)
        w.fields["scale"].setValue(60)
        self.assertEqual(keyframes(w.d[0], "scale"), [0, 60])
        QTest.keyClick(line, Qt.Key_BracketLeft)
        self.assertEqual(w.f, 0)

        def move():
            dialog = app.activeModalWidget()
            if isinstance(dialog, QInputDialog):
                dialog.setIntValue(6)
                dialog.accept()

        QTimer.singleShot(80, move)
        w.moveKey.trigger()
        self.assertEqual(w.f, 6)
        self.assertEqual(w.clock.text(), tc(6))
        QTimer.singleShot(80, lambda: app.activeModalWidget().reject())
        w.moveKey.trigger()
        self.assertEqual(keyframes(w.d[0]), [6, 60])
        w.apply("curve", channel="scale", mode="smooth")
        from curves import Graph
        from workspace import Choice

        def change_curve():
            dialog = app.activeModalWidget()
            try:
                graph = dialog.findChild(Graph)
                dialog.findChild(Choice).setCurrentIndex(3)
                pt = graph.handles()[0].toPoint()
                QTest.mousePress(graph, Qt.LeftButton, pos=pt)
                QTest.mouseMove(graph, pt - QPoint(49, 90))
                QTest.mouseRelease(graph, Qt.LeftButton, pos=pt - QPoint(49, 90))
                capture(dialog, "curve03")
            finally:
                dialog.accept()

        QTimer.singleShot(120, change_curve)
        w.interval.trigger()
        self.assertGreater(w.d[0]["intervals"]["scale"]["6"][0], 20)
        self.assertLess(w.d[0]["intervals"]["scale"]["6"][2], 25)
        line.setFocus()
        marker = QPoint(line.x(6), line.bounds(w.d[0]).bottom() - 9)
        for cancel in (True, False):
            QTest.mousePress(line, Qt.LeftButton, pos=marker)
            QTest.mouseMove(line, marker + QPoint(8, 0))
            if cancel:
                QTest.keyClick(line, Qt.Key_Escape)
            QTest.mouseRelease(line, Qt.LeftButton, pos=marker + QPoint(8, 0))
            self.assertEqual(w.f, 6 if cancel else 10)
        self.assertIn("10", w.d[0]["intervals"]["scale"])
        w.copyKey.trigger()
        w.seek(85)
        w.pasteKey.trigger()
        self.assertEqual(keyframes(w.d[0]), [10, 60, 85])
        w.detach()
        w.apply("set", start=12, track=2)
        w.seek(36)
        w.fit()
        w.propScroll.verticalScrollBar().setValue(0)
        from bench_seek import wait

        wait(lambda: w.currentKey in w.ram and bool(w.waves))
        for width, height in [(1366, 768), (1920, 1080), (2560, 1440)]:
            w.setFixedSize(width, height)
            QTest.qWait(80)
            w.fit()
            QTest.qWait(70)
            print(
                w.size(),
                w.devicePixelRatio(),
                w.f,
                w.fields["scale"].value(),
                flush=True,
            )
            capture(w, f"editor03-{width}-{w.devicePixelRatio()}")
        w.setMaximumSize(16777215, 16777215)
        w.setMinimumSize(0, 0)
        w.resize(1366, 768)
        dock = w.findChild(QDockWidget, "属性")
        dock.setFloating(True)
        dock.resize(282, 404)
        QTest.qWait(80)
        w.activateWindow()
        dock.activateWindow()
        w.keyButtons["scale"].setFocus()
        QTest.qWait(50)
        check_values(w)
        capture(dock, "narrow03")
        dock.setFloating(False)
        w.restoreState(w.defaultLayout)
        w.apply("add_track")
        line.lockTrack(4)
        self.assertTrue(w.apply("remove_track", track=3))
        self.assertIn(3, line.locked)
        w.history(w.undo, w.redo)
        self.assertIn(4, line.locked)
        path = self.root / "review.lilier"
        save(path, w.d)
        w.saved = w.d
        w.read(path)
        self.assertEqual(track_count(w.d), 7)
        self.assertEqual(w.d[1]["kind"], "audio")
        self.assertEqual(w.d[0]["speed"], 125)

    def close(self, w):
        w.saved = w.d
        w.close()


if __name__ == "__main__":
    unittest.main()

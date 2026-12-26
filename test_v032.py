"""Keyframe selection across channels and preview at discontinuous edits."""

import subprocess
import unittest
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import test_v031
from bench_seek import wait
from core import edit, keyframes, copy_bundle, probe, save, unpack
from preview import decode
from test_workspace import capture


class Linked(test_v031.EditorFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for f in (8, 24, 58, 71):
            cls.d = edit(cls.d, "key", channel="motion", frame=f, x=2 * f, y=0)

    def test_bundle(self):
        import json

        d = edit(self.d, "key", channel="gain", frame=18, value=27)
        d = edit(d, "key", channel="angle", frame=8, value=-15)
        d = edit(d, "key", channel="opacity", frame=24, value=55)
        pts = copy_bundle(d[0], [24, 18, 8])
        self.assertEqual(len(pts), 5)
        self.assertEqual(pts["gain"][0][:2], [10, [27]])
        self.assertEqual(pts["opacity"][0][0], 16)
        dest = edit(
            [dict(self.clip, src=16, start=4, length=110)],
            "key_bundle",
            action="paste",
            frame=40,
            points=pts,
        )
        self.assertEqual(keyframes(dest[0]), [40, 50, 56])
        self.assertEqual(copy_bundle(dest[0], [40, 50, 56]), pts)
        shifted = edit(dest, "key_bundle", action="move", frames=[40, 50, 56], delta=10)
        self.assertEqual(copy_bundle(shifted[0], [50, 60, 66]), pts)
        project = self.root / "linked.lilier"
        save(project, shifted)
        self.assertEqual(unpack(json.loads(project.read_text())), shifted)
        erased = edit(shifted, "key_bundle", action="delete", frames=[50, 60, 66])
        self.assertEqual(keyframes(erased[0]), [])
        self.assertEqual(erased[0]["gain"], 27)
        with self.assertRaises(ValueError):
            edit(
                [dict(self.clip, audio=False)],
                "key_bundle",
                action="paste",
                frame=30,
                points=pts,
            )
        for frame in [30, 104]:
            with self.assertRaises(ValueError):
                edit(d, "key_bundle", action="paste", frame=frame, points=pts)
        accepted = edit(d, "key_bundle", action="paste", frame=103, points=pts)
        self.assertEqual(keyframes(accepted[0])[-1], 119)
        with self.assertRaises(ValueError):
            edit(d, "key_bundle", action="move", frames=[18], delta=28)
        self.assertEqual(copy_bundle(d[0], [8, 18, 24]), pts)

    def test_linked_editor(self):
        w = self.window(self.d)
        line = w.line
        w.choose_channel("scale")
        w.seek(24)
        wait(lambda: w.currentKey in w.ram and bool(w.waves))
        QTest.qWait(100)
        keys = Qt.ControlModifier | Qt.AltModifier

        def pt(f):
            return QPoint(line.x(f), line.bounds(w.d[0]).bottom() - 9)

        def drag(a, b, mod=Qt.NoModifier, cancel=False):
            QTest.mousePress(line, Qt.LeftButton, mod, pos=pt(a))
            QTest.mouseMove(line, pt(b))
            if cancel:
                QTest.keyClick(line, Qt.Key_Escape)
            QTest.mouseRelease(line, Qt.LeftButton, pos=pt(b))

        def click(k):
            QTest.keyClick(line, k, keys)

        self.assertFalse(w.linkKeys.isChecked())
        button = next(
            obj
            for obj in w.linkKeys.associatedObjects()
            if hasattr(obj, "defaultAction")
        )
        button.setFocus()
        QTest.mouseMove(button)
        QTest.qWait(50)
        capture(button.parentWidget().parentWidget(), "linkedFocus032")
        QTest.mousePress(button, Qt.LeftButton)
        capture(button.parentWidget().parentWidget(), "linkedPress032")
        QTest.mouseRelease(button, Qt.LeftButton, pos=QPoint(-10, -10))
        self.assertFalse(w.linkKeys.isChecked())
        line.setFocus()
        click(Qt.Key_L)
        self.assertTrue(w.linkKeys.isChecked())
        drag(4, 62, Qt.ShiftModifier)
        self.assertEqual(w.keySet, {8, 24, 46, 58})
        self.assertIn("6 点", w.keyShift.text())
        QTest.qWait(80)
        capture(w, f"linked032-{w.devicePixelRatio()}")

        def menu():
            popup = QApplication.activePopupWidget()
            if popup:
                capture(popup, "linkedMenu032")
                popup.close()

        QTimer.singleShot(100, menu)
        QTest.mouseClick(line, Qt.RightButton, pos=pt(24))
        drag(58, 71)
        drag(58, 60, cancel=True)
        self.assertEqual(self.d, w.d)
        drag(58, 60)
        self.assertEqual(w.f, 60)
        self.assertEqual(w.keySet, {10, 26, 48, 60})
        self.assertEqual(keyframes(w.d[0], "scale"), [10, 26, 48, 71, 105])
        self.assertEqual(keyframes(w.d[0], "motion"), [10, 26, 60, 71])
        self.assertEqual(w.d[0]["intervals"]["scale"]["10"], [35, 60])
        QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w.keySet, {8, 24, 46, 58})
        self.assertTrue(w.linkKeys.isChecked())
        QTest.keyClick(line, Qt.Key_Escape)
        for f in (8, 24):
            w.seek(f)
            click(Qt.Key_K)
        click(Qt.Key_C)
        w.seek(30)
        click(Qt.Key_V)
        self.assertEqual(w.d, self.d)
        w.seek(32)
        click(Qt.Key_V)
        self.assertEqual(w.keySet, {32, 48})
        self.assertEqual(copy_bundle(w.d[0], [32, 48]), copy_bundle(self.d[0], [8, 24]))
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertEqual(keyframes(w.d[0]), keyframes(self.d[0]))
        click(Qt.Key_A)
        self.assertEqual(w.keySet, set(keyframes(self.d[0])))
        line.lockTrack(0)
        self.assertFalse(w.keySet)
        self.assertFalse(w.selectKeysBtn.isEnabled())
        line.lockTrack(0)
        click(Qt.Key_L)
        self.assertFalse(w.linkKeys.isChecked())
        w.replace([], None, [])
        self.assertFalse(w.linkKeys.isEnabled())
        QTest.qWait(70)
        self.assertFalse(w.keyShift.isVisible())
        self.assertFalse(w.keyClear.isVisible())
        capture(button.parentWidget().parentWidget(), "linkedDisabled032")

    def test_preroll(self):
        import shutil
        from unittest.mock import patch
        from types import SimpleNamespace

        # 14 seconds of small real files, marked UHD to exercise the scheduler.
        src = self.root / "continuous.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=r=30:d=14:s=160x90",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(src),
            ],
            check=True,
        )
        d = [
            dict(
                probe(shutil.copyfile(src, self.root / f"run{i}.mkv")),
                track=i,
                proxy_ok=True,
            )
            for i in range(3)
        ]
        d = edit(d, "split", 2, frame=360)
        d = edit(d, "set", 3, src=60, x=130)
        w = self.window(d)
        pv = w.preview
        w.timer.stop()
        pv.cancel_pending()
        # Check memory guard, then start two real processes without a timing race.
        w.play()
        self.assertEqual(pv.until, 300)
        parts = pv.batch
        pv.batch = parts[-6:]
        try:
            with (
                patch("preview.psutil.cpu_count", return_value=16),
                patch(
                    "preview.psutil.virtual_memory",
                    return_value=SimpleNamespace(available=0),
                ),
            ):
                pv.prime_next()
                self.assertIsNone(pv.trailing)
            pv.primed = False
            with (
                patch("preview.psutil.cpu_count", return_value=16),
                patch(
                    "preview.psutil.virtual_memory",
                    return_value=SimpleNamespace(available=8 * 1024**3),
                ),
            ):
                pv.prime_next()
                self.assertIsNotNone(pv.trailing)
                self.assertIn("cache2", w.jobs)
        finally:
            pv.batch = parts
        w.apply("set", gain=50)
        self.assertIsNone(pv.trailing)
        self.assertFalse(pv.busy)
        self.assertFalse(set(w.jobs) & {"cache", "cache2"})
        self.assertFalse(list(pv.path("all").parent.glob("*.part")))

    def test_cut_audio_and_picture(self):
        # Three continuous, silent lower layers and a white insert with audio.
        items = []
        for i in range(4):
            path = self.root / f"cut{i}.mkv"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color={'white' if i == 3 else 'black'}:r=30:d=3:s=320x180",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=r=48000:f=600:d=3",
                    "-c:v",
                    "ffv1",
                    "-c:a",
                    "pcm_s16le",
                    str(path),
                ],
                check=True,
            )
            items.append(
                dict(probe(path), track=i, gain=100 if i == 3 else 0, proxy_ok=True)
            )
        d = edit(items, "trim", 3, left=22, right=61)
        w = self.window(d)
        w.seek(0)
        w.play()
        pv = w.preview
        self.assertEqual(len(pv.batch), 6)
        wait(lambda: not w.playing)
        self.assertEqual(w.f, 89)
        frames = []
        for key, start, size in pv.windows(0, 90):
            frames.extend(decode(pv.path(key), 0, size))
        self.assertEqual(len(frames), 90)
        for i, (im, pcm) in enumerate(frames):
            self.assertEqual(im.pixelColor(160, 90).red() > 150, 22 <= i < 61, i)
            self.assertEqual(any(pcm), 22 <= i < 61, i)


if __name__ == "__main__":
    unittest.main()

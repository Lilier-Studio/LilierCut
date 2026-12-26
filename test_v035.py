"""Synchronized multi-camera reads and linked edge adjustments."""

from pathlib import Path
from copy import deepcopy
import array
import json
import subprocess
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSpinBox, QDialogButtonBox
from bench_seek import wait
from bench_uhd import camera_cuts
from core import (
    command,
    edit,
    preview_plan,
    preview_layers,
    probe,
    value_at,
    source_tick,
    save,
    unpack,
)
from preview import decode, key_for, versions_for
from test_v031 import EditorFixture
from test_workspace import capture, hover


class Revision(EditorFixture, unittest.TestCase):
    def test_effect_params(self):
        key = "ffmpeg.gblur.sigma"
        old = edit([self.clip], "set", fx=["柔焦"])
        new = edit(old, "effect_param", key=key, value=12)
        version = versions_for(old)
        self.assertNotEqual(
            key_for(old, 0, 15, 540, version), key_for(new, 0, 15, 540, version)
        )
        self.assertEqual(edit(new, "effect_param", key=key, value=5), old)
        for value in (0, 21, True, "5", 2.5):
            with self.assertRaises(ValueError):
                edit(old, "effect_param", key=key, value=value)
        with self.assertRaises(ValueError):
            edit(old, "effect_param", key="unknown", value=2)
        self.assertNotIn("fx_params", edit(new, "set", fx=[])[0])
        self.assertNotIn("fx_params", edit(new, "detach", track=1)[1])
        pasted = edit(
            new + [dict(self.clip, track=1)],
            "batch",
            action="attributes",
            source=0,
            indices=[1],
            channels=["fx"],
        )
        self.assertEqual(pasted[1]["fx_params"], {key: 12})
        path = self.root / "blur.lilier"
        save(path, new)
        self.assertEqual(unpack(json.loads(path.read_text())), new)

    def test_effect_render(self):
        from core import export_args
        from PySide6.QtGui import QImage
        import av

        old = edit([self.clip], "set", fx=["柔焦"], length=3)
        d = edit(old, "effect_param", key="ffmpeg.gblur.sigma", value=14)

        def still(doc):
            return QImage.fromData(
                subprocess.check_output(command(doc, "-", 720, 0, 1))
            )

        ref = still(d)
        self.assertNotEqual(ref, still(old))
        cache = self.root / "fx.mkv"
        out = self.root / "fx.mp4"
        for args in [
            command(d, cache, 720, 0, 3, preview=True),
            export_args(d, out, 720),
        ]:
            self.assertIn("gblur=sigma=14", args[args.index("-filter_complex") + 1])
            subprocess.run(args, check=True)
        with av.open(str(out)) as video:
            frames = list(video.decode(video=0))
            self.assertEqual(len(frames), 3)
            rgb = frames[0].to_rgb()
            exported = QImage(
                bytes(rgb.planes[0]),
                1280,
                720,
                rgb.planes[0].line_size,
                QImage.Format_RGB888,
            ).copy()
        for im in [next(iter(decode(cache, 0, 3)))[0], exported]:
            errors = [
                abs(im.pixelColor(x, y).red() - ref.pixelColor(x, y).red())
                for x in range(20, 1280, 37)
                for y in range(20, 720, 33)
            ]
            self.assertLess(sum(errors) / len(errors), 5)

    def test_effect_editor(self):
        w = self.window([self.clip])
        w.seek(36)
        w.visuals.reveal()
        w.visuals.search.setText("柔焦")
        QTest.qWait(70)
        QTest.keyClick(w.visuals.search, Qt.Key_Down)
        QTest.keyClick(w.visuals.tiles, Qt.Key_Space)
        row = w.fxParams["ffmpeg.gblur.sigma"]
        self.assertTrue(not w.effectPanel.dock.isHidden() and not w.playing)
        wait(lambda: w.currentKey in w.ram)
        QTest.qWait(100)
        capture(w, f"fx-default-{w.devicePixelRatio()}")
        field = row.field
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, "16")
        QTest.keyClick(field, Qt.Key_Escape)
        self.assertEqual(field.text(), "5")
        field.selectAll()
        QTest.keyClicks(field, "12")
        QTest.keyClick(field, Qt.Key_Return)
        self.assertEqual(w.d[0]["fx"][0]["params"]["sigma"], 12)
        wait(lambda: w.currentKey in w.ram)
        QTest.mouseMove(row.reset)
        QTest.qWait(90)
        capture(w.inspector, f"fx-panel-{w.devicePixelRatio()}")
        QTest.mousePress(row.reset, Qt.LeftButton)
        capture(w.inspector, "fx-pressed")
        QTest.mouseRelease(row.reset, Qt.LeftButton)
        self.assertEqual(field.value(), 5)
        w.history(w.undo, w.redo)
        self.assertEqual(field.value(), 12)
        w.line.lockTrack(0)
        self.assertFalse(field.isEnabled())

    def test_reset_speed(self):
        fast = edit([dict(self.clip, src=7, length=113)], "speed", value=125)
        w = self.window(fast)
        btn = w.resetSpeed
        self.assertTrue(btn.isEnabled())
        self.assertTrue(btn.accessibleName())
        w.seek(36)
        w.line.lockTrack(0)
        self.assertFalse(btn.isEnabled())
        w.line.lockTrack(0)
        QTest.mouseMove(btn)
        QTest.qWait(60)
        capture(w.inspector, "speed-hover")
        QTest.mousePress(btn, Qt.LeftButton)
        capture(w.inspector, "speed-press")
        QTest.mouseRelease(btn, Qt.LeftButton, pos=QPoint(-5, -5))
        self.assertFalse(w.undo)
        QTest.mouseClick(btn, Qt.LeftButton)
        self.assertEqual(
            (w.speed.value(), w.d[0]["length"], w.d[0]["src"]), (100, 113, 7)
        )
        self.assertEqual(w.f, 36)
        self.assertFalse(btn.isEnabled())
        self.assertEqual(len(w.undo), 1)
        capture(w.inspector, "speed-reset")
        w.line.setFocus()
        QTest.keyClick(w.line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w.d, fast)
        self.assertTrue(btn.isEnabled())
        btn.setFocus()
        QTest.keyClick(btn, Qt.Key_Space)
        self.assertEqual(w.speed.value(), 100)
        self.assertFalse(w.playing)
        self.assertTrue(w.line.hasFocus())

        blocked = fast + [dict(self.clip, start=95, length=20)]
        w.replace(blocked, None, blocked)
        QTest.mouseClick(btn, Qt.LeftButton)
        self.assertIn("重叠", w.statusBar().currentMessage())
        self.assertEqual(w.d, blocked)
        self.assertEqual(w.speed.value(), 125)
        self.assertFalse(w.undo)
        self.assertTrue(btn.isEnabled())

    def test_cameras(self):
        sources = []
        for i in range(5):
            src = self.root / f"camera{i}.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"nullsrc=s=320x180:r=30:d=6,geq=lum='30+mod(N*17+{31 * i},180)':cb={90 + i * 18}:cr=128",
                    "-f",
                    "lavfi",
                    "-i",
                    f"aevalsrc='0.22*sin(2*PI*({200 + i * 80}*t+80*t*t))':s=48000:d=6",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(src),
                ],
                check=True,
            )
            sources.append(
                dict(
                    probe(src),
                    proxy_ok=True,
                    scale=100 - i * 10,
                    track=i,
                    gain=10 + i,
                    opacity=80 if i else 100,
                )
            )
        d = camera_cuts(sources)
        original = deepcopy(d)

        def render(start, n, share):
            path = str(self.root / "switch%d.mkv")

            def separate(*args):
                return [(c, p, None) for c, p in preview_layers(*args)]

            with patch("core.preview_plan", preview_plan if share else separate):
                cmd = command(d, path, 180, start, n, preview=True, segment_frames=15)
            if share:
                self.assertEqual(cmd.count("-i"), 5)
            else:
                self.assertGreater(cmd.count("-i"), 5)
            subprocess.run(cmd, check=True)
            result = []
            for f in range(0, n, 15):
                p = Path(path % (f // 15))
                result.extend(decode(p, 0, min(15, n - f)))
                p.unlink()
            self.assertEqual(len(result), n)
            return result

        for start, n in [(0, 180), (23, 127)]:
            before = render(start, n, False)
            after = render(start, n, True)
            bad = []
            for f, ((im, p), (im2, q)) in enumerate(zip(before, after)):
                self.assertEqual(len(p), len(q))
                audio = max(
                    abs(x - y) for x, y in zip(array.array("h", p), array.array("h", q))
                )
                rgb = max(
                    abs(x - y)
                    for u in range(5, 320, 15)
                    for v in (12, 43, 90)
                    for x, y in zip(
                        im.pixelColor(u, v).getRgb(), im2.pixelColor(u, v).getRgb()
                    )
                )
                if audio > 3 or rgb > 5:
                    bad.append((start + f, rgb, audio))
            self.assertFalse(bad, bad[:8])
        self.assertEqual(d, original)
        self.assertGreater(command(d, "out.mp4").count("-i"), 5)

    def test_limits(self):
        c = dict(self.clip, length=30, proxy_ok=True)
        a = dict(c, track=1, src=90, start=90)

        def windows(a):
            return [w for _, _, w in preview_plan([c, a], 0, 150)]

        self.assertEqual(windows(a), [(0, 120)] * 2)
        for override in [
            dict(src=91),
            dict(src=91, start=91),
            dict(cut_30=False),
            dict(proxy_ok=False),
            dict(track=0),
            dict(speed=125),
            dict(motion=[[0, 20, 0]]),
            dict(kind="audio"),
            dict(keys={"gain": [[1, 70]]}),
        ]:
            self.assertEqual(windows(dict(a, **override)), [None, None])
        many = [
            dict(c, track=i % 2, start=i * 15, src=i * 15, length=15) for i in range(8)
        ]
        self.assertEqual(
            [w for _, _, w in preview_plan(many, 0, 120)].count((0, 90)), 6
        )

    def test_trim(self):
        d = edit(self.d, "speed", value=125)
        d = edit(d, "key", frame=7, channel="gain", value=65)
        d = edit(d, "key", frame=71, channel="gain", value=95)
        d = edit(d, "detach", track=1)
        d = edit(d, "batch", action="group", indices=[0, 1])
        frozen = deepcopy(d)

        def trim(d, **kw):
            return edit(d, "batch", action="trim", indices=[0, 1], **kw)

        result = trim(d, left_delta=7, right_delta=-4)
        for j, k in enumerate(("scale", "gain")):
            self.assertEqual(result[j]["length"], 85)
            for f in range(7, 92):
                self.assertEqual(source_tick(result[j], f - 7), source_tick(d[j], f))
                self.assertEqual(value_at(result[j], f, k), value_at(d[j], f, k))
        restored = trim(result, left_delta=-7, right_delta=4)
        for a, b in zip(restored, d):
            self.assertEqual(source_tick(a), source_tick(b))
            self.assertEqual(a["length"], b["length"])
        for kw in [
            dict(left_delta=-1),
            dict(right_delta=100),
            dict(left_delta=96),
            dict(left_delta=4, right_delta=-92),
            dict(right_delta=0.2),
            dict(left_delta=True),
        ]:
            with self.assertRaises(ValueError):
                trim(d, **kw)
        with self.assertRaises(ValueError):
            trim(d + [dict(self.clip, track=1, start=99, length=20)], right_delta=5)
        with self.assertRaises(ValueError):
            trim([dict(self.clip, track=i) for i in range(2)], left_delta=2)
        with self.assertRaises(ValueError):
            edit(d, "batch", action="trim", indices=[0], left_delta=2)
        self.assertEqual(d, frozen)
        mixed = edit(
            [dict(self.clip, start=0, length=30), dict(self.clip, start=45, length=15)],
            "batch",
            indices=[0, 1],
            action="group",
        )
        with self.assertRaises(ValueError):
            trim(mixed, left_delta=15)
        self.assertEqual([c["length"] for c in trim(mixed, left_delta=14)], [16, 1])

    def test_snap_and_interrupt(self):
        clips = [dict(self.clip, track=i, start=i * 14, length=80) for i in range(2)]
        d = edit(clips, "batch", indices=[0, 1], action="group")
        w = self.window(d)
        w.z = 4
        line = w.line
        w.seek(10)
        line.setFocus()
        QTest.qWait(55)
        for attempt in range(3):
            r = line.bounds(w.d[0])
            a = QPoint(r.left() + 2, r.center().y())
            b = a + QPoint(36, 0)
            QTest.mousePress(line, Qt.LeftButton, pos=a)
            QTest.mouseMove(line, b)
            if attempt == 0:
                w.search.setFocus()
                QTest.qWait(45)
                self.assertIsNone(line.drag)
                self.assertFalse(line.ghosts)
            QTest.mouseRelease(line, Qt.LeftButton, pos=b)
            if attempt == 0:
                self.assertEqual(w.d, d)
                line.setFocus()
                continue
            self.assertEqual(w.d[0]["start"], 10 if attempt == 1 else 9)
            self.assertEqual(w.d[1]["start"] - w.d[0]["start"], 14)
            w.history(w.undo, w.redo)
            self.assertEqual(w.f, 10)
            QTest.keyClick(line, Qt.Key_N)
        self.assertTrue(line.snap)

    def test_editor(self):
        d = [
            dict(
                self.clip,
                track=i,
                start=[0, 25, 55][i],
                length=[84, 72, 64][i],
                scale=100 - 20 * i,
                x=120 * i,
                opacity=80,
            )
            for i in range(3)
        ]
        grouped = edit(d, "batch", indices=[0, 1], action="group")
        w = self.window(grouped)
        line = w.line
        ratio = w.devicePixelRatio()
        w.seek(42)
        wait(lambda: w.currentKey in w.ram and bool(w.waves))
        QTest.qWait(90)
        capture(w, f"trim035-{ratio}")
        self.assertTrue(w.trimGroupBtn.isEnabled())
        line.lockTrack(1)
        self.assertFalse(w.trimGroupBtn.isEnabled())
        self.assertFalse(w.apply("trim", left_delta=6))
        line.lockTrack(1)
        line.setFocus()

        def drag(index, side, delta, cancel=False, invalid=False):
            r = line.bounds(w.d[index])
            a = QPoint(
                r.left() + 2 if side == "left" else r.right() - 2, r.center().y()
            )
            b = a + QPoint(round(delta * w.z), 0)
            hover(line, a + QPoint(18, 0))
            QTest.qWait(40)
            hover(line, a)
            QTest.qWait(55)
            self.assertIn("同步裁边", line.toolTip())
            self.assertEqual(line.cursor().shape(), Qt.SizeHorCursor)
            QTest.mousePress(line, Qt.LeftButton, pos=a)
            QTest.mouseMove(line, b)
            self.assertEqual(len(line.ghosts), 2)
            self.assertEqual(bool(line.invalid), invalid)
            self.assertEqual(bool(line.hint), not invalid)
            if cancel or invalid:
                capture(w, "invalid035" if invalid else "drag035")
            if cancel:
                QTest.keyClick(line, Qt.Key_Escape)
            QTest.mouseRelease(line, Qt.LeftButton, pos=b)
            self.assertFalse(line.drag or line.ghosts)

        drag(1, "left", -4, invalid=True)
        self.assertEqual(grouped, w.d)
        self.assertEqual(w.f, 42)
        drag(0, "left", 7, cancel=True)
        self.assertEqual(w.f, 42)
        self.assertEqual(grouped, w.d)
        drag(0, "left", 7)
        self.assertEqual(
            [(c["start"], c["length"]) for c in w.d], [(7, 77), (32, 65), (55, 64)]
        )
        self.assertEqual(w.f, 7)
        drag(1, "right", -5)
        self.assertEqual([c["length"] for c in w.d], [72, 60, 64])
        self.assertEqual(w.f, 91)
        for _ in range(2):
            QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(grouped, w.d)
        self.assertEqual(len(w.undo), 0)
        w.seek(42)
        states = []

        def open_dialog(accept):
            def change():
                dlg = QApplication.activeModalWidget()
                if not dlg:
                    return
                try:
                    left = dlg.findChild(QSpinBox, "left_delta")
                    right = dlg.findChild(QSpinBox, "right_delta")
                    ok = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                    states.append([left.hasFocus(), ok.isEnabled()])
                    left.setValue(-5)
                    states[-1].append(ok.isEnabled())
                    capture(dlg, f"error035-{ratio}")
                    left.selectAll()
                    QTest.keyClicks(left, "5")
                    right.setFocus()
                    right.selectAll()
                    QTest.keyClicks(right, "-3")
                    states[-1].append(ok.isEnabled())
                    capture(dlg, f"dialog035-{ratio}")
                    if not accept:
                        QTest.keyClick(right, Qt.Key_Escape)
                    elif ok.isEnabled():
                        QTest.mouseMove(ok)
                        QTest.mousePress(ok, Qt.LeftButton)
                        capture(dlg, "press035")
                        QTest.mouseRelease(ok, Qt.LeftButton)
                finally:
                    if dlg.isVisible():
                        dlg.reject()

            line.setFocus()
            QTest.qWait(55)
            QTimer.singleShot(120, change)
            QTest.keyClick(line, Qt.Key_T, Qt.ControlModifier | Qt.AltModifier)

        open_dialog(False)
        self.assertEqual(grouped, w.d)
        open_dialog(True)
        self.assertEqual(states, [[True, False, False, True]] * 2)
        self.assertEqual(
            [(c["start"], c["length"]) for c in w.d], [(5, 76), (30, 64), (55, 64)]
        )
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.selection(), {0, 1})
        self.assertEqual(w.i, 0)
        self.assertEqual(w.f, 5)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, grouped)
        self.assertEqual(w.f, 42)
        w.selectAllClips()
        self.assertFalse(w.trimGroupBtn.isEnabled())
        w.replace([], None, [])
        self.assertFalse(w.trimGroupBtn.isEnabled())


if __name__ == "__main__":
    unittest.main()

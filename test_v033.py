"""Regression coverage for short source jumps, color animation and paste attributes."""

from pathlib import Path
import array
import json
import subprocess
import unittest
from copy import deepcopy
import av

from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDockWidget, QDialogButtonBox, QCheckBox
from PySide6.QtTest import QTest

from bench_seek import wait
from core import (
    edit,
    keyframes,
    probe,
    command,
    save,
    unpack,
    value_at,
    anchors,
    COLOR_DEFAULTS,
    export_args,
    preview_layers,
    color_active,
)
from preview import decode
from test_v031 import EditorFixture
from test_workspace import capture


class Revision(EditorFixture, unittest.TestCase):
    def test_cuts(self):

        p = self.root
        src = p / "jump.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "nullsrc=s=320x180:r=30:d=6,geq=lum='30+mod(N*17,180)':cb=128:cr=128",
                "-f",
                "lavfi",
                "-i",
                "aevalsrc='0.25*sin(2*PI*(220*t+112*t*t))':s=48000:d=6",
                "-c:v",
                "libx264",
                "-g",
                "120",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                str(src),
            ],
            check=True,
        )
        c = dict(probe(src), proxy_ok=True, scale=70)
        d = [
            dict(c, start=i, src=j, length=n, x=x)
            for i, j, n, x in [
                (6, 33, 24, 0),
                (30, 36, 28, 150),
                (58, 76, 40, -400),
                (98, 109, 41, 200),
            ]
        ]
        self.assertTrue(c["cut_30"])
        p0 = deepcopy(d)

        def run(start, amount, optimized):
            d2 = [dict(clip, cut_30=optimized) for clip in d]
            path = str(p / ("a%d.mkv" if optimized else "b%d.mkv"))
            a = command(d2, path, 180, start, amount, preview=True, segment_frames=15)
            self.assertEqual(
                a.count("-i"), 1 if optimized else (3 if start == 45 else 4)
            )
            subprocess.run(a, check=True)
            frames = []
            for i in range(0, amount, 15):
                frames.extend(decode(path % (i // 15), 0, min(15, amount - i)))
                Path(path % (i // 15)).unlink()
            return frames

        for f, n in [(0, 150), (21, 104), (45, 88)]:
            before = run(f, n, False)
            after = run(f, n, True)
            bad = []
            for i, ((ia, sa), (ib, sb)) in enumerate(zip(before, after)):
                err = max(
                    abs(ia.pixelColor(x, 90).red() - ib.pixelColor(x, 90).red())
                    for x in (20, 80, 160, 240, 300)
                )
                aud = max(
                    abs(a - b)
                    for a, b in zip(array.array("h", sa), array.array("h", sb))
                )
                if err > 4 or aud > 3:
                    bad.append((f + i, err, aud))
            self.assertEqual(len(after), n)
            self.assertEqual(len(before), n)
            self.assertFalse(bad, bad[:5])
        self.assertEqual(d, p0)
        self.assertEqual(command(d, "out.mp4", 720).count("-i"), 4)
        for kw in [
            dict(x=90, scale=60),
            dict(cut_30=False),
            dict(speed=75),
            dict(src=122),
            dict(start=31),
            dict(motion=[[1, 0, 0]]),
        ]:
            altered = deepcopy(d)
            altered[1].update(kw)
            self.assertGreater(len(list(preview_layers(altered, 0, 150))), 1)

    def test_legacy(self):
        c = dict(self.clip, proxy_ok=True)
        c.pop("cut_30")
        legacy = edit([c], "split", frame=60)
        p = self.root / "legacy.lilier"
        save(p, legacy)
        before = p.read_bytes()
        w = self.window([])
        w.read(p)
        wait(lambda: "cadence" not in w.jobs)
        self.assertFalse(w.changed())
        self.assertEqual(len(list(preview_layers(w.preview.render_doc(), 0, 120))), 1)
        self.assertNotIn("cut_30", w.d[0])
        self.assertEqual(p.read_bytes(), before)

    def test_grade(self):
        p = self.root / "grade.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x93604a:s=320x180:r=30:d=2",
                "-c:v",
                "ffv1",
                str(p),
            ],
            check=True,
        )
        clip = probe(p)
        d = [clip]
        for k, a, b in [
            ("brightness", -35, 35),
            ("contrast", 10, 190),
            ("saturation", 0, 200),
            ("hue", -165, 165),
        ]:
            for f, v in [(5, a), (15, b)]:
                d = edit(d, "key", channel=k, frame=f, value=v)
            d = edit(d, "interval", channel=k, frame=5, mode=[45, 92, 20, 75])

        def rgb(img):
            return img.pixelColor(160, 90).getRgb()[:3]

        out = self.root / "grade.mp4"
        subprocess.run(export_args(d, out, 720), check=True)
        selected = [4, 5, 6, 10, 14, 15, 16]
        with av.open(str(out)) as video:
            colors = {
                i: tuple(bytes(frame.to_rgb().planes[0])[:3])
                for i, frame in enumerate(video.decode(video=0))
                if i in selected
            }
        cache = self.root / "graded.mkv"
        subprocess.run(command(d, cache, 180, 4, 17, preview=True), check=True)
        frames = list(decode(cache, 0, 17))
        for f in selected:
            values = {k: value_at(d[0], f, k) for k in COLOR_DEFAULTS}
            expected = rgb(
                QImage.fromData(
                    subprocess.check_output(
                        command([dict(clip, **values)], "-", 180, f, 1)
                    )
                )
            )
            for actual in (rgb(frames[f - 4][0]), colors[f]):
                self.assertLessEqual(
                    max(abs(a - b) for a, b in zip(actual, expected)),
                    7,
                    (f, actual, expected),
                )
        self.assertNotEqual(colors[5], colors[15])
        split = edit(d, "split", frame=9)
        for k in COLOR_DEFAULTS:
            self.assertEqual(value_at(split[1], 11, k), value_at(d[0], 11, k))
        with self.assertRaises(ValueError):
            edit(d, "set", hue=181)
        self.assertFalse(color_active(edit(d, "reset_color")[0]))
        doc = edit([self.clip], "set", brightness=-10, hue=20)
        doc = edit(doc, "key", frame=24, channel="contrast", value=120)
        pair = edit(doc, "detach", track=1)
        self.assertFalse(color_active(pair[1]))
        self.assertEqual(value_at(edit(pair, "join", other=1)[0], 24, "contrast"), 120)
        with self.assertRaises(ValueError):
            edit(pair, "set", 1, saturation=105)

    def test_attributes(self):
        d = edit(self.d, "set", fx=["柔焦"], hue=-30)
        d = edit(d, "trim", left=15)
        d = edit(d, "set", start=7)
        d = edit(d, "key", channel="gain", frame=34, value=28)
        d = edit(d, "speed", value=125)
        d.extend(
            [
                dict(self.clip, src=30, start=90, track=1, length=80, x=-49),
                dict(self.clip, src=5, start=30, track=2, length=40, x=34),
            ]
        )
        pasted = edit(
            d,
            "batch",
            action="attributes",
            source=0,
            indices=[1, 2],
            channels=["gain", "hue", "scale", "fx"],
        )
        for a, b in zip(d[1:], pasted[1:]):
            for k in ["track", "start", "src", "length", "path", "x"]:
                self.assertEqual(a[k], b[k])
            self.assertEqual(b["fx"], ["柔焦"])
            for f in range(b["length"]):
                for k in ["scale", "gain", "hue"]:
                    self.assertEqual(
                        value_at(b, b["start"] + f, k), value_at(d[0], 7 + f, k)
                    )
        project = self.root / "grade.lilier"
        save(project, pasted)
        self.assertEqual(unpack(json.loads(project.read_text())), pasted)
        self.assertFalse(color_active(d[1]))
        d[-1]["audio"] = False
        with self.assertRaises(ValueError):
            edit(
                d,
                "batch",
                action="attributes",
                source=0,
                indices=[1, 2],
                channels=["gain"],
            )
        self.assertEqual(d[1]["gain"], 100)

    def test_editor(self):
        d = self.d
        for f in (8, 24, 58, 71):
            d = edit(d, "key", channel="motion", frame=f, x=2 * f, y=0)
        w = self.window(d)
        w.seek(24)
        w.choose_channel("scale")
        wait(lambda: w.currentKey in w.ram and bool(w.waves))
        w.propScroll.verticalScrollBar().setValue(999)
        w.line.setFocus()
        QTest.qWait(65)
        capture(w, "neutral033")
        for k, a, b in [
            ("brightness", -20, 24),
            ("contrast", 85, 135),
            ("hue", 0, 120),
            ("saturation", 100, 155),
        ]:
            w.choose_channel(k)
            w.seek(4)
            QTest.mouseClick(w.gradePanel.keys[k], Qt.LeftButton)
            field = w.fields[k]
            for f, v in ((4, a), (44, b)):
                w.seek(f)
                field.setFocus()
                field.selectAll()
                QTest.keyClicks(field, str(v))
                QTest.keyClick(field, Qt.Key_Return)
                self.assertEqual(value_at(w.d[0], f, k), v)
            self.assertEqual(keyframes(w.d[0], k), [4, 44])
        w.seek(24)
        w.propScroll.verticalScrollBar().setValue(999)
        w.choose_channel("hue")
        wait(lambda: w.currentKey in w.ram)
        self.assertEqual(w.fields["hue"].value(), 60)
        field = w.fields["hue"]
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, "-56")
        QTest.keyClick(field, Qt.Key_Escape)
        self.assertEqual(field.value(), 60)
        self.assertEqual(keyframes(w.d[0], "hue"), [4, 44])
        QTest.qWait(60)
        capture(w, f"grade033-{w.devicePixelRatio()}")
        panel = w.findChild(QDockWidget, "属性")
        panel.setFloating(True)
        panel.resize(282, 410)
        QTest.qWait(90)
        w.propScroll.verticalScrollBar().setValue(999)
        QTest.mouseMove(w.resetColor)
        QTest.qWait(50)
        capture(panel, "narrow033")
        self.assertEqual(w.propScroll.horizontalScrollBar().maximum(), 0)
        QTest.mousePress(w.resetColor, Qt.LeftButton)
        capture(panel, "reset033")
        QTest.mouseRelease(w.resetColor, Qt.LeftButton, pos=QPoint(-10, -10))
        self.assertTrue(color_active(w.d[0]))
        QTest.mouseClick(w.resetColor, Qt.LeftButton)
        self.assertFalse(color_active(w.d[0]))
        self.assertEqual(keyframes(w.d[0], "scale"), [8, 24, 46, 71, 105])
        self.assertFalse(w.resetColor.isEnabled())
        w.history(w.undo, w.redo)
        self.assertEqual(w.fields["hue"].value(), 60)
        panel.setFloating(False)
        w.restoreState(w.defaultLayout)
        w.activateWindow()
        w.line.setFocus()
        QTest.qWait(95)
        QTest.keyClick(w.line, Qt.Key_C, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertTrue(w.attr_source)
        others = [dict(self.clip, track=1), dict(self.clip, track=2, src=7, length=90)]
        w.replace(others, None, others)
        w.selectAllClips()
        w.line.lockTrack(1)
        self.assertFalse(w.pasteAttrs.isEnabled())
        w.line.lockTrack(1)
        w.selectAllClips()
        self.assertTrue(w.pasteAttrs.isEnabled())

        def open_dialog(accept):
            def choose():
                dlg = QApplication.activeModalWidget()
                if not dlg:
                    return
                if not accept:
                    states.append("cancel")
                    QTest.keyClick(dlg, Qt.Key_Escape)
                    return
                for box in dlg.findChildren(QCheckBox):
                    box.setChecked(False)
                ok = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                states.append(ok.isEnabled())
                for k in COLOR_DEFAULTS:
                    box = dlg.findChild(QCheckBox, "attr_" + k)
                    box.setFocus()
                    QTest.keyClick(box, Qt.Key_Space)
                capture(dlg, "paste033")
                if ok.isEnabled():
                    QTest.mouseClick(ok, Qt.LeftButton)
                else:
                    dlg.reject()

            w.line.setFocus()
            QTest.qWait(80)
            self.assertTrue(w.isActiveWindow())
            QTimer.singleShot(130, choose)
            QTest.keyClick(w.line, Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier)

        states = []
        open_dialog(False)
        self.assertEqual(w.d, others)
        open_dialog(True)
        self.assertEqual(states, ["cancel", False])
        for clip in w.d:
            self.assertEqual(value_at(clip, 24, "hue"), 60)
            self.assertFalse(anchors(clip, "motion"))
        self.assertEqual(w.selection(), {0, 1})
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, others)
        w.replace([self.clip], None, [self.clip])
        self.assertTrue(w.direct())
        w.fields["contrast"].setValue(105)
        self.assertFalse(w.direct())
        w.replace([], None, [])
        self.assertFalse(w.copyAttrs.isEnabled())
        self.assertFalse(w.pasteAttrs.isEnabled())


if __name__ == "__main__":
    unittest.main()

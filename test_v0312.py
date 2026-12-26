"""Source framing, timeline gap removal, marks and export on disposable media."""

import json
import subprocess
import unittest
from copy import deepcopy
from unittest.mock import patch

import av
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit, QSpinBox

import canvas
import core
import workspace
from bench_seek import wait
from framing_ui import open_framing
from preview import decode, key_for, versions_for
from test_v031 import EditorFixture
from test_v039 import still
from test_workspace import capture


class Revision(EditorFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        image = QImage(320, 180, QImage.Format_RGB32)
        paint = QPainter(image)
        for i, color in enumerate(("red", "lime", "blue", "white")):
            paint.fillRect(i % 2 * 160, i // 2 * 90, 160, 90, QColor(color))
        paint.end()
        path = cls.root / "quadrants.png"
        if not image.save(str(path)):
            raise RuntimeError("test image")
        cls.image = core.probe(path)
        cls.shots = [
            dict(cls.clip, start=90, src=70, length=30),
            dict(cls.clip, start=10, length=30),
            dict(cls.clip, start=48, src=30, length=22),
            dict(cls.clip, track=1, start=32, length=28),
        ]

    def test_crop_pixels(self):
        for opts, expected in [
            ([0, 0, 0, 0, True, False], "lime"),
            ([0, 0, 0, 0, False, True], "blue"),
            ([0, 0, 0, 0, True, True], "white"),
            ([50, 0, 0, 50, True, True], "lime"),
            ([0, 50, 50, 0, False, False], "blue"),
        ]:
            doc = core.edit([self.image], "framing", value=opts)
            ref = QColor(expected).getRgb()[:3]
            im = still(doc, 0)
            rgb = im.pixelColor(80, 40).getRgb()[:3]
            self.assertLess(max(abs(a - b) for a, b in zip(ref, rgb)), 8, (opts, rgb))
        self.assertNotIn("framing", self.image)

    def test_framing_rejected(self):
        for v in (
            None,
            [0] * 6,
            [True, 0, 0, 0, True, False],
            [50, 10, 46, 0, False, False],
            [0, 99, 0, 0, False, False],
            [0, 0, -1, 0, True, True],
            [0] * 4,
        ):
            with self.assertRaises(ValueError):
                core.edit([self.clip], "framing", value=v)
            with self.assertRaises(ValueError):
                core.check([dict(self.clip, framing=v)])
        with self.assertRaises(ValueError):
            core.edit(
                [dict(self.clip, kind="audio")],
                "framing",
                value=list(canvas.FULL_FRAME),
            )

    def test_crop_persistence_and_cache(self):
        d = core.edit([self.clip], "aspect", value="9:16", fill=True)
        d = core.edit(d, "captions", rows=[[25, 42, "第一句"]])
        opts = [4, 20, 7, 11, True, False]
        new = core.edit(d, "framing", value=opts)
        opts[0] = 70
        self.assertEqual(new[0]["framing"][0], 4)
        path = self.root / "crop.lilier"
        core.save(path, new)
        raw = json.loads(path.read_text())
        self.assertEqual(raw["version"], 8)
        self.assertEqual(core.check(core.unpack(raw)), new)
        self.assertNotEqual(
            key_for(new, 0, 60, 360, versions_for(new)),
            key_for(d, 0, 60, 360, versions_for(d)),
        )
        self.assertEqual(core.edit(new, "framing", value=list(canvas.FULL_FRAME)), d)
        self.assertEqual(core.format_version(d), 7)
        sound = core.edit(new, "detach", track=1)
        self.assertNotIn("framing", sound[-1])
        self.assertEqual(sound[0]["framing"], new[0]["framing"])
        joined = core.edit(sound, "join", other=1)
        self.assertEqual(joined[0]["framing"], new[0]["framing"])
        self.assertNotIn("framing", core.edit(new, "clear_motion", fx=[])[0])

    def test_crop_retime_segments(self):
        d = core.edit(
            [dict(self.clip, length=60)], "framing", value=[10, 10, 10, 10, True, False]
        )
        rev = core.edit(d, "reverse")
        self.assertEqual(still(rev, 0), still(d, 59))
        hold = core.edit(d, "freeze", frame=20, length=8)
        self.assertEqual(still(hold, 25), still(d, 20))
        split = core.edit(d, "split", frame=30)
        split = core.edit(split, "framing", 1, value=[0, 15, 0, 15, False, True])
        self.assertEqual(len(list(core.preview_layers(split, 0, 60))), 2)
        tx = core.edit(split, "transition", indices=[0, 1], kind="dissolve", frames=8)
        path = self.root / "cropped.mkv"
        subprocess.run(
            core.command(tx, path, 180, 20, 20, preview=True), check=True, timeout=20
        )
        frames = list(decode(path, 0, 20))
        self.assertEqual(len(frames), 20)
        for f in (20, 29, 34, 39):
            ref = still(tx, f)
            decoded = frames[f - 20][0]
            avg = (
                sum(
                    abs(ref.pixelColor(x, 45).red() - decoded.pixelColor(x, 45).red())
                    for x in range(5, 320, 10)
                )
                / 32
            )
            self.assertLess(avg, 10)

    def test_gaps_order_and_groups(self):
        doc = core.edit(self.shots, "captions", rows=[[1, 10, "固定时间"]])
        original = deepcopy(doc)
        self.assertEqual(list(core.gaps(doc, 0)), [(0, 10), (40, 48), (70, 90)])
        single = core.edit(doc, "close_gaps", track=0, frame=47)
        self.assertEqual([c["start"] for c in single], [82, 10, 40, 32])
        whole = core.edit(doc, "close_gaps", track=0)
        self.assertEqual([c["start"] for c in whole], [52, 0, 30, 32])
        self.assertEqual(whole.captions, doc.captions)
        self.assertEqual([c["src"] for c in whole], [c["src"] for c in doc])
        self.assertEqual(doc, original)
        for f in (10, 48, 90, 120, True):
            with self.assertRaises(ValueError):
                core.edit(doc, "close_gaps", track=0, frame=f)
        grouped = core.edit(doc, "batch", action="group", indices=[0, 3])
        with self.assertRaisesRegex(ValueError, "编组"):
            core.edit(grouped, "close_gaps", track=0)
        self.assertEqual(grouped[0]["start"], 90)
        with self.assertRaises(ValueError):
            core.edit(whole, "close_gaps", track=0)

    def test_gap_transition(self):
        d = core.edit(
            [
                dict(self.clip, start=15, length=40),
                dict(self.clip, start=55, src=40, length=35),
            ],
            "transition",
            indices=[0, 1],
            kind="dissolve",
            frames=10,
        )
        compact = core.edit(d, "close_gaps", track=0)
        self.assertEqual(still(d, 55), still(compact, 40))

    def test_mark_range(self):
        d = core.edit([self.clip], "mark", side="out", frame=42)
        self.assertEqual(core.marked_range(d), (0, 42))
        new = core.edit(d, "mark", side="in", frame=42)
        self.assertEqual(core.marked_range(new), (42, 42))
        self.assertEqual(
            core.check(core.unpack(json.loads(json.dumps(core.pack(new))))), new
        )
        self.assertEqual(core.edit(new, "mark", side="clear"), [self.clip])
        self.assertIsNone(core.marked_range(core.edit(new, "set", length=42)))
        self.assertEqual(core.marked_range(core.edit(d, "set", length=20)), (0, 19))
        for val in (-1, 43, 150, True):
            with self.assertRaises(ValueError):
                core.edit(d, "mark", side="in", frame=val)
        for marks in (1, [2, 1], [False, 7], [1.0, 9], [1], [-2, 5]):
            with self.assertRaises(ValueError):
                core.unpack(dict(core.pack(new), marks=marks))

    def test_export_pixels(self):
        for encoder, ext in [("libx264", "mp4"), ("png", "png")]:
            target = self.root / ("custom." + ext)
            count = 1 if ext == "png" else 15
            doc = core.edit([self.image], "framing", value=[0, 0, 0, 0, True, False])
            subprocess.run(
                core.export_args(
                    doc,
                    target,
                    encoder=encoder,
                    resolution=(640, 480),
                    start=10,
                    count=count,
                ),
                check=True,
                timeout=25,
            )
            with av.open(str(target)) as movie:
                frames = list(movie.decode(video=0))
                self.assertEqual(len(frames), count)
                self.assertEqual((frames[0].width, frames[0].height), (640, 480))
            if ext == "png":
                img = QImage(str(target))
                self.assertLess(img.pixelColor(30, 20).value(), 8)
                self.assertGreater(img.pixelColor(40, 85).green(), 240)
        for spec in (
            (0, 720),
            (721, 1280),
            (4096, 4096),
            [224],
            (True, 230),
            "1920x1080",
            (4098, 720),
        ):
            with self.assertRaises(ValueError):
                core.export_args([self.clip], self.root / "bad.mp4", resolution=spec)

    def test_crop_gui(self):
        w = self.window([])
        self.assertFalse(w.frameAction.isEnabled())
        self.assertFalse(w.gapAction.isEnabled())
        w.replace([self.clip], None, [self.clip])
        w.seek(36)
        w.line.lockTrack(0)
        self.assertIsNone(open_framing(w))
        w.line.lockTrack(0)
        w.line.setFocus()
        QTest.keyClick(w.line, Qt.Key_F, Qt.ControlModifier | Qt.AltModifier)
        wait(lambda: w.rail.current is not None,2000)
        self.assertIsNone(QApplication.activeModalWidget())
        dlg = w.rail.current
        src = dlg.source
        wait(lambda: not src.pix.isNull() and not dlg.result.pixmap().isNull())
        self.assertFalse(dlg.applyBtn.isEnabled())
        pt = src.box().topLeft().toPoint()
        dest = pt + QPoint(round(src.image_rect().width() * .1), round(src.image_rect().height() * .2))
        QTest.mouseMove(src, pt)
        QTest.mousePress(src, Qt.LeftButton, pos=pt)
        QTest.mouseMove(src, dest)
        self.assertEqual(dlg.values()[:2], [10, 20])
        capture(dlg, f"0312-drag-{w.devicePixelRatio()}")
        QTest.keyClick(dlg, Qt.Key_Escape)
        QTest.mouseRelease(src, Qt.LeftButton, pos=dest)
        self.assertEqual(dlg.values(), list(canvas.FULL_FRAME))
        self.assertTrue(dlg.isVisible())
        dlg.set_margins([20, 10, 20, 10])
        pt = src.box().center().toPoint()
        dest = pt + QPoint(round(src.image_rect().width() * .1), 0)
        QTest.mousePress(src, Qt.LeftButton, pos=pt)
        QTest.mouseMove(src, dest)
        QTest.mouseRelease(src, Qt.LeftButton, pos=dest)
        self.assertEqual(dlg.values()[:4], [30, 10, 10, 10])
        dlg.fields[2].setValue(90)
        self.assertFalse(dlg.applyBtn.isEnabled())
        self.assertIn("5%", dlg.status.text())
        dlg.fields[2].setValue(10)
        dlg.mirror.setFocus()
        QTest.keyClick(dlg.mirror, Qt.Key_Space)
        wait(lambda: dlg.applyBtn.isEnabled())
        QTest.mouseMove(dlg.applyBtn)
        QTest.qWait(60)
        capture(dlg, f"0312-final-{w.devicePixelRatio()}")
        QTest.mousePress(dlg.applyBtn, Qt.LeftButton)
        capture(dlg, f"0312-pressed-{w.devicePixelRatio()}")
        QTest.mouseRelease(dlg.applyBtn, Qt.LeftButton)
        self.assertEqual(w.d[0]["framing"], [30, 10, 10, 10, True, False])
        self.assertFalse(w.direct())
        self.assertEqual(w.f, 36)
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertTrue(w.direct())
        w.history(w.redo, w.undo)
        dlg = open_framing(w)
        dlg.reset.click()
        wait(lambda: dlg.applyBtn.isEnabled())
        dlg.reject()
        self.assertFalse(w.direct())
        self.assertNotIn("cropResult", w.jobs)
        self.assertNotIn("cropSource", w.jobs)

    def test_gap_gui(self):
        w = self.window(deepcopy(self.shots))
        w.seek(103)
        line = w.line
        line.lockTrack(0)
        self.assertFalse(w.apply("close_gaps", track=0))
        line.lockTrack(0)
        self.assertFalse(w.undo)

        def respond(yes):
            box = QApplication.activeModalWidget()
            capture(box, f"0312-confirm-{w.devicePixelRatio()}")
            if yes:
                next(b for b in box.buttons() if b.text() == "消除空隙").click()
            else:
                QTest.keyClick(box, Qt.Key_Escape)

        QTimer.singleShot(100, lambda: respond(False))
        w.gapAction.trigger()
        self.assertFalse(w.undo)
        QTimer.singleShot(100, lambda: respond(True))
        w.gapAction.trigger()
        self.assertEqual(w.f, 65)
        self.assertEqual(len(w.undo), 1)
        self.assertFalse(w.gapAction.isEnabled())
        w.history(w.undo, w.redo)
        self.assertEqual(w.f, 103)

        def single():
            menu = QApplication.activePopupWidget()
            capture(menu, f"0312-menu-{w.devicePixelRatio()}")
            act = next(
                (a for a in menu.actions() if a.text().startswith("消除此空隙")), None
            )
            if act:
                QTest.mouseClick(
                    menu, Qt.LeftButton, pos=menu.actionGeometry(act).center()
                )
            else:
                menu.close()

        QTimer.singleShot(100, single)
        QTest.mouseClick(line, Qt.RightButton, pos=QPoint(line.x(75), line.y(0) + 12))
        self.assertEqual(w.f, 83)
        self.assertEqual(w.d[0]["start"], 70)
        self.assertEqual(len(w.undo), 1)

    def test_mark_and_export_gui(self):
        w = self.window([self.clip])
        w.seek(36)
        key = w.currentKey
        QTest.keyClick(w.line, Qt.Key_I)
        self.assertEqual(w.currentKey, key)
        self.assertTrue(w.direct())
        w.seek(80)
        QTest.keyClick(w.line, Qt.Key_O)
        self.assertEqual(core.marked_range(w.d), (36, 80))
        QTest.keyClick(w.line, Qt.Key_I, Qt.ShiftModifier)
        self.assertEqual(w.f, 36)
        w.search.setFocus()
        QTest.keyClicks(w.search, "io")
        self.assertEqual(core.marked_range(w.d), (36, 80))
        w.search.clear()
        w.line.setFocus()
        capture(w.line, f"0312-marks-{w.devicePixelRatio()}")
        flags = []

        def configure():
            dlg = QApplication.activeModalWidget()
            try:
                flags.extend(x.value() for x in dlg.findChildren(QSpinBox))
                combos = {
                    x.accessibleName(): x for x in dlg.findChildren(workspace.Choice)
                }
                combos["导出分辨率"].setCurrentIndex(3)
                fields = {x.accessibleName(): x for x in dlg.findChildren(QLineEdit)}
                fields["导出宽度"].setText("641")
                fields["导出高度"].setText("480")
                ok = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                flags.append(ok.isEnabled())
                fields["导出宽度"].setText("640")
                flags.append(ok.isEnabled())
                capture(dlg, f"0312-export-{w.devicePixelRatio()}")
            finally:
                dlg.accept()

        QTimer.singleShot(130, configure)
        options = workspace.export_settings(w)
        self.assertEqual(flags, [36, 80, False, True])
        self.assertEqual(options["resolution"], (640, 480))
        self.assertEqual(options["count"], 45)
        self.assertEqual(options["start"], 36)
        # Let Qt finish tearing down the modal shortcut context before the next key.
        QTest.qWait(60)
        w.line.setFocus()
        QTest.keyClick(w.line, Qt.Key_X, Qt.AltModifier)
        self.assertIsNone(core.marked_range(w.d))
        w.history(w.undo, w.redo)
        self.assertEqual(core.marked_range(w.d), (36, 80))

    def test_outside_marks_and_sizes(self):
        w = self.window([self.clip])
        w.apply("mark", side="in", frame=120)
        w.apply("set", length=75)
        flags = []

        def configure():
            dlg = QApplication.activeModalWidget()
            try:
                scope = next(
                    c
                    for c in dlg.findChildren(workspace.Choice)
                    if c.accessibleName() == "导出范围"
                )
                ok = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                flags.append(ok.isEnabled())
                scope.setCurrentIndex(0)
                flags.append(ok.isEnabled())
            finally:
                dlg.reject()

        QTimer.singleShot(90, configure)
        self.assertIsNone(workspace.export_settings(w))
        self.assertEqual(flags, [False, True])
        QTest.qWait(60)
        for width, height in [(1366, 768), (1920, 1080), (2560, 1440)]:
            w.setFixedSize(width, height)
            w.seek(36)
            QTest.qWait(120)
            dlg = open_framing(w)
            dlg.flip.click()
            wait(dlg.applyBtn.isEnabled)
            self.assertTrue(dlg.rect().contains(dlg.applyBtn.geometry()))
            dlg.scroll.ensureWidgetVisible(dlg.result,0,4)
            QTest.qWait(40)
            visible = dlg.result.visibleRegion().boundingRect()
            self.assertEqual(visible,dlg.result.rect())
            self.assertEqual(dlg.scroll.horizontalScrollBar().maximum(),0)
            self.assertTrue(w.frameButton.isVisible())
            capture(w.rail.dock, f"0312-inspector-{width}-{w.devicePixelRatio()}")
            dlg.reject()
            QTest.qWait(40)

    def test_upgrade_gui(self):
        old = self.root / "prior.lilier"
        new = self.root / "v8.lilier"
        core.save(old, [self.clip])
        data = old.read_bytes()
        w = self.window([])
        w.read(old)
        w.apply("mark", side="in", frame=25)
        with patch(
            "app.QFileDialog.getSaveFileName",
            side_effect=[(str(old), ""), (str(new), "")],
        ):
            self.assertFalse(w.write())
            self.assertTrue(w.write())
        self.assertEqual(old.read_bytes(), data)
        w.read(new)
        self.assertFalse(w.changed())
        self.assertEqual(w.d.marks, [25, None])


if __name__ == "__main__":
    unittest.main()

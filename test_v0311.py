"""Native editing, frame-accurate time maps, captions and range exports on disposable media."""

import array
import json
import subprocess
import unittest
import wave
from copy import deepcopy
from itertools import pairwise
from unittest.mock import patch

import av
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QSpinBox

import canvas
import core
import workspace
from basics_ui import choose_canvas, open_captions, open_time
from bench_seek import wait
from preview import decode, key_for, versions_for
from test_v031 import EditorFixture
from test_v039 import still
from test_workspace import capture
from timeline import RULER
from transition_ui import open_transition


class Revision(EditorFixture, unittest.TestCase):
    def test_reverse_mapping(self):
        src = [dict(self.clip, src=10, length=60, start=10)]
        rev = core.edit(src, "reverse")
        self.assertEqual(
            [core.source_tick(rev[0], x) for x in (0, 15, 59)], [6900, 5400, 1000]
        )
        for pos in [10, 24, 25, 42, 69]:
            self.assertEqual(still(rev, pos), still([self.clip], 79 - pos))
        split = core.edit(rev, "split", frame=30)
        self.assertEqual(core.source_tick(split[1]), 4900)
        self.assertEqual(still(split, 30), still(rev, 30))
        trimmed = core.edit(rev, "trim", left=15, right=56)
        self.assertEqual(trimmed[0]["src"], 64)
        self.assertEqual(core.edit(trimmed, "trim", left=10, right=70), rev)
        self.assertEqual(core.edit(rev, "reverse"), src)

    def test_reverse_audio(self):
        path = self.root / "pcm.wav"
        with wave.open(str(path), "wb") as audio:
            audio.setparams((1, 2, 48000, 0, "NONE", ""))
            audio.writeframes(
                array.array(
                    "h", [1000 + i * 100 for i in range(45) for _ in range(1600)]
                ).tobytes()
            )
        doc = core.edit([core.probe(path)], "reverse")
        pcm = array.array(
            "h",
            subprocess.check_output(
                core.command(doc, "-", start=2, count=40, audition=True)
            ),
        )
        self.assertEqual(len(pcm), 40 * 3200)
        levels = [pcm[i * 3200 + 1200] for i in (0, 14, 15, 29, 30, 39)]
        self.assertTrue(all(a > b for a, b in pairwise(levels)), levels)

    def test_freeze(self):
        d = core.edit(
            [
                dict(self.clip, length=55),
                dict(self.clip, start=55, length=30),
                dict(self.clip, track=1, length=5),
            ],
            "key",
            frame=20,
            channel="brightness",
            value=15,
        )
        out = core.edit(d, "freeze", frame=20, length=18)
        self.assertEqual(
            [(c["start"], c["length"]) for c in out],
            [(0, 20), (20, 18), (38, 35), (73, 30), (0, 5)],
        )
        self.assertTrue(out[1]["hold"])
        self.assertFalse(out[1]["audio"])
        self.assertEqual(out[1]["brightness"], 15)
        self.assertEqual(still(out, 20), still(out, 37))
        self.assertEqual(still(out, 37), still(d, 20))
        self.assertEqual(still(out, 39), still(d, 21))
        pcm = array.array(
            "h",
            subprocess.check_output(
                core.command(out, "-", start=13, count=35, audition=True)
            ),
        )
        self.assertTrue(any(pcm[: 3 * 3200]))
        self.assertFalse(any(pcm[10 * 3200 : 20 * 3200]))
        self.assertTrue(any(pcm[30 * 3200 :]))

    def test_ramp_and_trim(self):
        original = [dict(self.clip, length=90, src=11)]
        d = core.edit(original, "ramp", rates=[50, 200, 100])
        self.assertEqual(core.edit(d, "speed", value=100), original)
        n = core.duration(d)
        self.assertLess(n, 90)
        cut = core.edit(d, "split", frame=13)
        trimmed = core.edit(d, "trim", left=13, right=n - 3)
        for f in (13, 25, n - 4):
            expected = core.source_tick(d[0], f)
            self.assertEqual(core.source_tick(cut[1], f - 13), expected)
            self.assertEqual(core.source_tick(trimmed[0], f - 13), expected)
            self.assertEqual(still(trimmed, f), still([self.clip], expected // 100))
        self.assertEqual(core.edit(trimmed, "trim", left=0, right=n), d)
        self.assertEqual(
            core.edit(cut, "speed", 1, value=100)[1]["src"],
            core.source_tick(d[0], 13) // 100,
        )

    def test_retime_segments(self):
        for op, kw in [
            ("reverse", {}),
            ("freeze", {"frame": 10, "length": 30}),
            ("ramp", {"rates": [25, 50, 400]}),
        ]:
            d = core.edit([dict(self.clip, length=120)], op, **kw)
            path = self.root / (op + ".mkv")
            subprocess.run(
                core.command(d, path, 180, 5, 45, preview=True), check=True, timeout=30
            )
            frames = list(decode(path, 0, 45))
            self.assertEqual(len(frames), 45)
            for pos in [0, 14, 15, 30, 44]:
                ref = still(d, 5 + pos)
                im = frames[pos][0]
                errors = [
                    abs(ref.pixelColor(x, y).red() - im.pixelColor(x, y).red())
                    for x in range(6, 320, 19)
                    for y in range(8, 180, 17)
                ]
                self.assertLess(sum(errors) / len(errors), 6, (op, pos))
            if op == "ramp":
                for _, pcm in frames:
                    self.assertTrue(any(pcm))

    def test_invalid_edits(self):
        d = [dict(self.clip, length=60), dict(self.clip, start=60, length=60)]
        before = deepcopy(d)
        for op, kw in [
            ("freeze", {"frame": 60}),
            ("freeze", {"frame": 10, "length": True}),
            ("ramp", {"rates": [20, 30, 40]}),
            ("ramp", {"rates": [50] * 3}),
            ("aspect", {"value": "???"}),
            ("captions", {"rows": [[0, 8, "a"], [7, 12, "b"]]}),
        ]:
            with self.assertRaises(ValueError):
                core.edit(d, op, **kw)
        self.assertEqual(d, before)
        with self.assertRaises(ValueError):
            core.edit([dict(self.clip, total=400, length=301)], "reverse")
        with self.assertRaises(ValueError):
            core.edit(
                core.edit(d, "reverse"), "transition", indices=[0, 1], kind="dissolve"
            )
        with self.assertRaises(ValueError):
            core.edit(core.edit(d, "reverse"), "speed", value=125)
        for kw in (
            {"reverse": 1},
            {"hold": True},
            {"ramp": [0, 0, 0, 99], "ramp_at": 0},
            {"_rate": [1, 1, 1]},
        ):
            with self.assertRaises(ValueError):
                core.check([dict(self.clip, **kw)])

    def test_project_metadata(self):
        original = core.edit([], "aspect", value="9:16", fill=True)
        self.assertNotEqual(original, [])
        d = core.edit(original, "add", path=self.clip["path"])
        d = core.edit(d, "captions", rows=[[15, 30, "测试"]], style=[60, "yellow", 12])
        d = core.edit(d, "add_track")
        d = core.edit(d, "reverse")
        path = self.root / "canvas.lilier"
        core.save(path, d)
        raw = json.loads(path.read_text())
        self.assertEqual(raw["version"], 7)
        self.assertEqual(core.check(core.unpack(raw)), d)
        self.assertTrue(d.fill)
        self.assertEqual(canvas.style(d), [60, "yellow", 12])
        self.assertEqual(canvas.dimensions(d, 1080), (1080, 1920))
        self.assertEqual(core.track_count(d), 6)
        self.assertEqual(canvas.captions(original), [])
        self.assertIsInstance(core.pack([self.clip]), list)

    def test_caption_pixels_cache(self):
        src = [self.clip]
        body = "利莉尔 100% : [x] ,; 'test' \\ %{n}\n测试"
        d = core.edit(src, "captions", rows=[[12, 25, body]])
        versions = versions_for(src)
        for f in [11, 12, 24, 25]:
            active = 12 <= f < 25
            self.assertEqual(still(src, f) != still(d, f), active)
            self.assertEqual(
                key_for(src, f, 1, 180, versions) != key_for(d, f, 1, 180, versions),
                active,
            )
        self.assertEqual(core.edit(d, "captions", rows=[]), src)
        for rows in ([[0, 2, " "]], [[2, 1, "q"]], [[0, 2, "\x00"]], [[True, 2, "q"]]):
            with self.assertRaises(ValueError):
                core.edit(src, "captions", rows=rows)

    def test_canvas_and_fill(self):
        for aspect in canvas.ASPECTS:
            doc = core.edit([self.clip], "aspect", value=aspect)
            image = still(doc, 0)
            self.assertEqual(
                (image.width(), image.height()), canvas.dimensions(doc, 180)
            )
        fit = core.edit([self.clip], "aspect", value="9:16")
        fill = core.edit(fit, "aspect", value="9:16", fill=True)
        self.assertLess(still(fit, 0).pixelColor(40, 30).value(), 10)
        self.assertGreater(still(fill, 0).pixelColor(40, 30).value(), 20)

    def test_export_range(self):
        doc = core.edit([self.clip], "aspect", value="9:16", fill=True)
        doc = core.edit(
            doc, "captions", rows=[[12, 17, "短片测试"]], style=[80, "white", 10]
        )
        for kind, ext, count in [
            ("libx264", "mp4", 8),
            ("wav", "wav", 8),
            ("png", "png", 1),
        ]:
            path = self.root / ("range." + ext)
            subprocess.run(
                core.export_args(doc, path, 720, kind, start=12, count=count),
                check=True,
                timeout=25,
            )
            if kind == "wav":
                with wave.open(str(path)) as audio:
                    self.assertEqual(
                        (
                            audio.getframerate(),
                            audio.getnchannels(),
                            audio.getnframes(),
                        ),
                        (48000, 2, 12800),
                    )
            elif kind == "png":
                im = QImage(str(path))
                self.assertEqual((im.width(), im.height()), (720, 1280))
                self.assertEqual(
                    im,
                    QImage.fromData(
                        subprocess.check_output(core.command(doc, "-", 720, 12, 1))
                    ),
                )
            else:
                with av.open(str(path)) as video:
                    frames = list(video.decode(video=0))
                    self.assertEqual(len(frames), 8)
                    self.assertEqual((frames[0].width, frames[0].height), (720, 1280))
                    self.assertTrue(video.streams.audio)
        for start, count in [(-1, 10), (1, 0), (0, 151), (150, 1), (False, 1)]:
            with self.assertRaises(ValueError):
                core.export_args(doc, "sample.mp4", start=start, count=count)

    def test_time_gui(self):
        w = self.window([self.clip])
        w.seek(36)
        w.line.lockTrack(0)
        self.assertIsNone(open_time(w))
        w.line.lockTrack(0)
        QTest.keyClick(w.line, Qt.Key_R, Qt.ControlModifier | Qt.AltModifier)
        wait(lambda: w.rail.current is not None,2000)
        self.assertIsNone(QApplication.activeModalWidget())
        dlg = w.rail.current
        dlg.mode.setCurrentIndex(2)
        dlg.rates[0].setValue(70)
        QTest.qWait(100)
        capture(dlg, f"0311-ramp-{w.devicePixelRatio()}")
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertFalse(w.undo)
        dlg = open_time(w)
        dlg.applyBtn.click()
        self.assertTrue(w.d[0]["reverse"])
        self.assertFalse(w.direct())
        w.history(w.undo, w.redo)
        dlg = open_time(w)
        dlg.mode.setCurrentIndex(1)
        dlg.hold.setValue(24)
        dlg.applyBtn.click()
        self.assertTrue(w.d[w.i]["hold"])
        self.assertEqual(w.f, 36)
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, [self.clip])

    def test_caption_gui(self):
        w = self.window([self.clip])
        w.seek(36)
        dlg = choose_canvas(w)
        dlg.aspect.setCurrentIndex(1)
        dlg.fill.click()
        dlg.applyBtn.click()
        self.assertEqual(canvas.aspect(w.preview.d), "9:16")
        self.assertFalse(w.direct())
        dlg = open_captions(w)
        dlg.add.click()
        dlg.body.setPlainText("第一句中文")
        dlg.end.setValue(32)
        self.assertFalse(dlg.applyBtn.isEnabled())
        dlg.end.setValue(58)
        dlg.color.setCurrentIndex(1)
        dlg.sizeField.setValue(72)
        wait(lambda: not dlg.image.pixmap().isNull())
        capture(dlg, f"0311-caption-{w.devicePixelRatio()}")
        dlg.applyBtn.click()
        self.assertEqual(w.d.captions, [[36, 59, "第一句中文"]])
        self.assertEqual(w.preview.d.captions, w.d.captions)
        wait(lambda: w.currentKey in w.ram)
        QTest.qWait(120)
        capture(w, f"0311-editor-{w.devicePixelRatio()}")
        self.assertEqual(w.line.track_top, RULER + 26)
        QTest.mouseDClick(w.line, Qt.LeftButton, pos=QPoint(w.line.x(40), RULER + 8))
        wait(lambda: w.rail.current is not None,2000)
        self.assertIsNone(QApplication.activeModalWidget())
        dlg = w.rail.current
        self.assertEqual(dlg.body.toPlainText(), "第一句中文")
        dlg.remove.click()
        dlg.reject()
        self.assertTrue(w.d.captions)
        w.history(w.undo, w.redo)
        self.assertFalse(canvas.captions(w.d))
        self.assertEqual(w.line.track_top, RULER)
        w.history(w.undo, w.redo)
        self.assertTrue(w.direct())

    def test_srt_and_upgrade(self):
        w = self.window([])
        self.assertFalse(w.timeAction.isEnabled())
        self.assertFalse(w.captionAction.isEnabled())
        src = self.root / "old.lilier"
        out = self.root / "v7.lilier"
        core.save(src, [self.clip])
        original = src.read_bytes()
        w.read(src)
        srt = self.root / "import.srt"
        srt.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\n字幕内容\n", encoding="utf-8-sig"
        )
        dlg = open_captions(w)
        for _ in range(2):
            dlg.load.click()
            self.assertIsNone(QApplication.activeModalWidget())
            dlg.child.path.setText(str(srt))
            dlg.child.applyBtn.click()
        self.assertEqual(dlg.rows, [[0, 30, "字幕内容"]])
        self.assertIn("重叠", dlg.status.text())
        dlg.applyBtn.click()
        with patch(
            "app.QFileDialog.getSaveFileName",
            side_effect=[(str(src), ""), (str(out), "")],
        ):
            self.assertFalse(w.write())
            self.assertTrue(w.write())
        self.assertEqual(src.read_bytes(), original)
        w.read(out)
        self.assertFalse(w.changed())
        self.assertEqual(w.d.captions[0][2], "字幕内容")

    def test_export_gui(self):
        w = self.window([dict(self.clip, start=15, length=45)])
        w.seek(36)
        flags = []

        def configure():
            dlg = QApplication.activeModalWidget()
            choices = {
                x.accessibleName(): x for x in dlg.findChildren(workspace.Choice)
            }
            start, end = dlg.findChildren(QSpinBox)
            choices["导出范围"].setCurrentIndex(1)
            flags.append((start.value(), end.value()))
            choices["导出范围"].setCurrentIndex(2)
            start.setValue(40)
            end.setValue(35)
            flags.append(
                dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).isEnabled()
            )
            choices["导出类型"].setCurrentIndex(2)
            capture(dlg, f"0311-export-{w.devicePixelRatio()}")
            dlg.accept()

        QTimer.singleShot(100, configure)
        options = workspace.export_settings(w)
        self.assertEqual(flags, [(15, 59), False])
        self.assertEqual(
            (options["encoder"], options["start"], options["count"]), ("png", 36, 1)
        )
        path = self.root / "gui.png"
        w.render(path, **options)
        wait(lambda: "export" not in w.jobs)
        self.assertFalse(QImage(str(path)).isNull())
        w.render(path, **options)
        self.assertIn("已存在", w.statusBar().currentMessage())

    def test_vertical_loop(self):
        d = core.edit(
            [dict(self.clip, length=60), dict(self.clip, src=80, start=60, length=60)],
            "aspect",
            value="9:16",
            fill=True,
        )
        w = self.window(d)
        w.selectAllClips()
        dlg = open_transition(w)
        dlg.loop.click()
        wait(lambda: dlg.loopTimer.isActive())
        self.assertLess(w.view.transitionImage.width(), w.view.transitionImage.height())
        dlg.stop_preview()

    def test_caption_drag(self):
        d = core.edit(
            [self.clip],
            "captions",
            rows=[[20, 50, "第一句"], [70, 92, "第二句"]],
            style=[62, "cyan", 10],
        )
        w = self.window(d)
        w.seek(36)
        line = w.line
        line.setFocus()
        QTest.qWait(100)

        def drag(frame, dx, cancel=False):
            pt = QPoint(line.x(frame), RULER + 12)
            dest = pt + QPoint(round(dx * w.z), 0)
            QTest.mousePress(line, Qt.LeftButton, pos=pt)
            QTest.mouseMove(line, dest)
            self.assertIsNotNone(line.captionHint)
            capture(line, f"0311-drag-{w.devicePixelRatio()}")
            if cancel:
                QTest.keyClick(line, Qt.Key_Escape)
            QTest.mouseRelease(line, Qt.LeftButton, pos=dest)

        drag(30, 9, True)
        self.assertFalse(w.undo)
        self.assertEqual(w.f, 36)
        drag(30, 9)
        self.assertEqual(w.d.captions[0][:2], [29, 59])
        self.assertEqual(w.f, 29)
        drag(29, 4)
        self.assertEqual(w.d.captions[0][:2], [33, 59])
        pt = QPoint(line.x(59) - 2, RULER + 12)
        dest = QPoint(line.x(82), pt.y())
        QTest.mousePress(line, Qt.LeftButton, pos=pt)
        QTest.mouseMove(line, dest)
        QTest.mouseRelease(line, Qt.LeftButton, pos=dest)
        self.assertEqual(w.d.captions[0][:2], [33, 70])
        self.assertEqual(canvas.style(w.d), [62, "cyan", 10])
        self.assertEqual(len(w.undo), 3)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d.captions[0][:2], [33, 59])

    def test_sizes_and_save_captions(self):
        w = self.window([self.clip])
        w.seek(36)
        for width, height in [(1366, 768), (1920, 1080), (2560, 1440)]:
            w.setFixedSize(width, height)
            dlg = open_captions(w)
            dlg.new()
            dlg.body.setPlainText("标题 · 一段示例字幕")
            QTest.qWait(150)
            self.assertTrue(dlg.rect().contains(dlg.applyBtn.geometry()))
            path = self.root / f"test-{width}.srt"
            for _ in range(2):
                dlg.save.click()
                self.assertIsNone(QApplication.activeModalWidget())
                dlg.child.path.setText(str(path))
                dlg.child.applyBtn.click()
            self.assertIn("已存在",dlg.child.status.text())
            dlg.child.reject()
            self.assertIn("标题", path.read_text(encoding="utf-8-sig"))
            QTest.mouseMove(dlg.applyBtn)
            QTest.qWait(80)
            capture(dlg, f"0311-hover-{width}-{w.devicePixelRatio()}")
            QTest.mousePress(dlg.applyBtn, Qt.LeftButton)
            capture(dlg, f"0311-press-{width}-{w.devicePixelRatio()}")
            QTest.mouseRelease(dlg.applyBtn, Qt.LeftButton, pos=QPoint(-4, -4))
            dlg.reject()
            QTest.qWait(40)
        self.assertFalse(w.undo)


if __name__ == "__main__":
    unittest.main()

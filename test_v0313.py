"""Audio sample, timeline and persistence checks on disposable source material."""

import json
import subprocess
import unittest
import wave
from array import array
from copy import deepcopy
from unittest.mock import patch

import av
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDockWidget

import core
import cue_points
import fades
from bench_seek import wait
from preview import key_for, versions_for
from sound_ui import open_fade, open_points
from test_v031 import EditorFixture
from test_v039 import still
from test_workspace import capture


def pcm(doc, start=0, count=None):
    cmd = core.command(
        doc, "-", start=start, count=count or core.duration(doc) - start, audition=True
    )
    return array("h", subprocess.check_output(cmd, timeout=20))


def key(doc, start=0, n=15):
    return key_for(doc, start, n, 360, versions_for(doc))


class Revision(EditorFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        path = cls.root / "left-right.wav"
        with wave.open(str(path), "wb") as output:
            output.setparams((2, 2, 48000, 0, "NONE", ""))
            output.writeframes(array("h", [8000, 3000] * 240000).tobytes())
        cls.sound = core.probe(path)
        cls.pair = [
            dict(cls.sound, start=60, length=90, track=1),
            dict(cls.sound, length=90),
        ]

    def test_fades_and_split(self):
        for curve in fades.CURVES:
            d = core.edit([self.sound], "fade", incoming=40, outgoing=40, curve=curve)
            data = pcm(d)
            self.assertEqual(len(data), 150 * 3200)
            self.assertEqual(list(data[:2]), [0, 0])
            self.assertEqual(list(data[-2:]), [0, 0])
            self.assertEqual(list(data[75 * 3200 : 75 * 3200 + 2]), [8000, 3000])
            self.assertAlmostEqual(
                data[20 * 3200], 5657 if curve == "sine" else 4000, delta=1
            )
            self.assertEqual(pcm(d, 11, 132), data[11 * 3200 : 143 * 3200])
            split = core.edit(d, "split", frame=10)
            split = core.edit(split, "split", 1, frame=125)
            self.assertEqual(pcm(split), data)
            self.assertEqual(key(d, 125), key(split, 125))
            self.assertEqual(key(d, 55), key([self.sound], 55))
            self.assertNotEqual(key(d, 0), key([self.sound], 0))
            self.assertEqual(core.edit(d, "fade", incoming=0, outgoing=0), [self.sound])

    def test_edge_preservation(self):
        d = core.edit(
            [self.sound],
            "fade",
            incoming=45,
            outgoing=18,
            curve="linear",
            tail_curve="smooth",
        )
        split = core.edit(d, "split", frame=15)
        changed = core.edit(
            split,
            "fade",
            1,
            incoming=30,
            outgoing=30,
            curve="linear",
            tail_curve="sine",
        )
        self.assertEqual(changed[1]["fades"][0], [30, 45, 15, "linear"])
        self.assertEqual(pcm(d, 10, 60), pcm(changed, 10, 60))
        shorter = core.edit(d, "trim", left=6, right=145)
        self.assertEqual(shorter[0]["fades"], d[0]["fades"])
        self.assertEqual(pcm(shorter, 6, 1)[0], 0)
        with self.assertRaises(ValueError):
            core.edit(d, "trim", right=40)

    def test_retime_audio(self):
        for op, kw in [
            ("reverse", {}),
            ("ramp", {"rates": [50, 170, 90]}),
            ("speed", {"value": 125}),
        ]:
            doc = core.edit([self.sound], op, **kw)
            d = core.edit(doc, "fade", incoming=40, outgoing=40)
            data = pcm(d)
            n = core.duration(d)
            for f, expected in [
                (0, 0),
                (15, 3000),
                (30, 6000),
                (48, 8000),
                (n - 30, 6000),
                (n - 10, 2000),
            ]:
                self.assertAlmostEqual(data[f * 3200], expected, delta=12)
            part = pcm(d, 11, n - 20)
            self.assertLessEqual(
                max(abs(a - b) for a, b in zip(part, data[3200 * 11 :])), 12
            )

    def test_gain_and_detach(self):
        d = core.edit([self.clip], "fade", incoming=35, outgoing=25)
        separated = core.edit(d, "detach", track=1)
        self.assertNotIn("fades", separated[0])
        self.assertEqual(separated[1]["fades"], d[0]["fades"])
        joined = core.edit(separated, "join", other=1)
        self.assertEqual(joined[0]["fades"], d[0]["fades"])
        held = core.edit(d, "freeze", frame=15, length=10)
        self.assertNotIn("fades", held[1])
        self.assertEqual(held[2]["fades"][0][2], 15)
        keyed = core.edit([self.sound], "key", channel="gain", frame=0, value=50)
        keyed = core.edit(keyed, "key", channel="gain", frame=40, value=100)
        faded = core.edit(keyed, "fade", incoming=40, outgoing=0)
        self.assertEqual(faded[0]["keys"], keyed[0]["keys"])
        self.assertAlmostEqual(
            pcm(faded)[20 * 3200], pcm(keyed)[20 * 3200] / 2, delta=1
        )

    def test_crossfade(self):
        original = deepcopy(self.pair)
        d = core.edit(self.pair, "fade", 1, incoming=10, outgoing=0, curve="smooth")
        for curve in fades.CURVES:
            mix = core.edit(d, "crossfade", indices=[0, 1], curve=curve)
            data = pcm(mix, 60, 30)
            self.assertEqual(mix[1]["fades"][0], d[1]["fades"][0])
            self.assertEqual(core.duration(mix), 150)
            self.assertEqual([c["start"] for c in mix], [60, 0])
            self.assertEqual(self.pair, original)
            self.assertAlmostEqual(
                data[15 * 3200], 11314 if curve == "sine" else 8000, delta=2
            )
            self.assertEqual(data[0], 8000)
            self.assertEqual(data[-1], 3000)
            if curve != "sine":
                self.assertEqual(set(data[::2]), {8000})

    def test_invalid_fades(self):
        for kw in [
            {"incoming": True, "outgoing": 5},
            {"incoming": 100, "outgoing": 51},
            {"incoming": 1, "outgoing": -1},
            {"incoming": 4, "outgoing": 1, "curve": "x"},
        ]:
            with self.assertRaises(ValueError):
                core.edit([self.clip], "fade", **kw)
        for pair in (
            [],
            [None, None],
            [[20, 10, 0, "linear"], None],
            [[1, 2, 1, "x"], None],
            [None, [1, 2, -1, "smooth"]],
        ):
            with self.assertRaises(ValueError):
                core.check([dict(self.clip, fades=pair)])
        for changes in (
            {"start": 90},
            {"start": 0},
            {"length": 5},
            {"track": 0},
            {"audio": False},
        ):
            with self.assertRaises(ValueError):
                core.edit(
                    [dict(self.pair[0], **changes), self.pair[1]],
                    "crossfade",
                    indices=[0, 1],
                )
        d = core.edit(self.pair, "fade", 1, incoming=80, outgoing=0)
        with self.assertRaises(ValueError):
            core.edit(d, "crossfade", indices=[0, 1])
        self.assertIsNone(d[1]["fades"][1])

    def test_export_and_segment(self):
        d = core.edit([self.sound], "fade", incoming=45, outgoing=30, curve="smooth")
        out = self.root / "range.wav"
        subprocess.run(
            core.export_args(d, out, encoder="wav", start=11, count=124),
            check=True,
            timeout=20,
        )
        with wave.open(str(out)) as audio:
            self.assertEqual(audio.getnframes(), 124 * 1600)
            self.assertEqual(
                audio.readframes(audio.getnframes()), pcm(d, 11, 124).tobytes()
            )
        path = self.root / "fade-%d.mkv"
        subprocess.run(
            core.command(d, path, 180, 0, 120, preview=True, segment_frames=60),
            check=True,
            timeout=25,
        )
        for ix in range(2):
            with av.open(str(self.root / f"fade-{ix}.mkv")) as vid:
                data = b"".join(
                    bytes(f.planes[0])[: f.samples * 4] for f in vid.decode(audio=0)
                )
                self.assertEqual(data[: 60 * 6400], pcm(d, ix * 60, 60).tobytes())
        target = self.root / "mix.mp4"
        subprocess.run(
            core.export_args(d, target, resolution=(320, 180), count=60),
            check=True,
            timeout=20,
        )
        decoded = array(
            "h",
            subprocess.check_output(
                ["ffmpeg", "-v", "error", "-i", str(target), "-vn", "-f", "s16le", "-"]
            ),
        )
        self.assertLess(abs(decoded[3200]), 1000)
        self.assertGreater(decoded[54 * 3200], 6000)

    def test_v9_round_trip(self):
        d = core.edit([self.clip], "aspect", value="9:16", fill=True)
        d = core.edit(d, "captions", rows=[[12, 56, "字幕"]])
        d = core.edit(d, "mark", side="in", frame=20)
        d = core.edit(d, "framing", value=[5, 10, 2, 8, False, True])
        self.assertEqual(core.format_version(d), 8)
        marked = core.edit(
            d, "point", frame=45, action="add", note="节奏 · 节点", color="gold"
        )
        self.assertEqual(still(marked, 45), still(d, 45))
        self.assertEqual(key(marked, 35), key(d, 35))
        self.assertEqual(core.edit(marked, "point", action="remove", frame=45), d)
        mixed = core.edit(marked, "fade", incoming=15, outgoing=20)
        mixed = core.edit(mixed, "add_track")
        path = self.root / "points.lilier"
        core.save(path, mixed)
        raw = json.loads(path.read_text())
        self.assertEqual(raw["version"], 9)
        self.assertEqual(core.check(core.unpack(raw)), mixed)
        self.assertEqual(mixed.marks, [20, None])
        self.assertEqual(mixed.points, marked.points)
        for points in (
            None,
            [[True, "", "sky"]],
            [[2, "", "bad"]],
            [[1, "note\n", "mint"]],
            [[3, "", "rose"], [3, "", "gold"]],
        ):
            with self.assertRaises(ValueError):
                core.unpack(dict(raw, points=points))

    def test_point_changes(self):
        d = core.edit([self.clip], "point", action="add", frame=122, note="音乐")
        d = core.edit(d, "point", action="add", frame=10)
        self.assertEqual([r[0] for r in d.points], [10, 122])
        for frame in (10, 122, -1, 150, False):
            with self.assertRaises(ValueError):
                core.edit(d, "point", action="add", frame=frame)
        with self.assertRaises(ValueError):
            core.edit(d, "point", action="update", frame=122, to=10)
        short = core.edit(d, "set", length=60)
        self.assertEqual(short.points, d.points)
        short = core.edit(
            short, "point", action="update", frame=122, to=2, color="rose"
        )
        self.assertEqual(short.points[0], [2, "音乐", "rose"])
        self.assertEqual(d.points[1], [122, "音乐", "sky"])

    def test_fade_gui(self):
        w = self.window([])
        self.assertFalse(w.fadeAction.isEnabled())
        self.assertFalse(w.line.pointActions["add"].isEnabled())
        w.replace([self.clip], None, [self.clip])
        w.seek(36)
        w.line.setFocus()
        QTest.qWait(100)
        w.line.lockTrack(0)
        self.assertIsNone(open_fade(w))
        w.line.lockTrack(0)
        QTest.keyClick(w.line, Qt.Key_B, Qt.ControlModifier | Qt.AltModifier)
        wait(lambda: w.rail.current is not None,2000)
        self.assertIsNone(QApplication.activeModalWidget())
        dlg = w.rail.current
        self.assertFalse(dlg.applyBtn.isEnabled())
        dlg.fields[0].setValue(100)
        dlg.fields[1].setValue(60)
        self.assertFalse(dlg.applyBtn.isEnabled())
        self.assertFalse(dlg.listen.isEnabled())
        dlg.fields[0].setValue(30)
        dlg.curves[1].setCurrentIndex(2)
        QTest.qWait(80)
        QTest.mouseMove(dlg.applyBtn)
        QTest.qWait(50)
        capture(dlg, f"0313-fade-{w.devicePixelRatio()}")
        dlg.listen.click()
        self.assertTrue(dlg.mix.active)
        dlg.fields[1].setValue(45)
        self.assertFalse(dlg.mix.active)
        self.assertNotIn("speechMix", w.jobs)
        self.assertFalse(w.undo)
        QTest.mousePress(dlg.applyBtn, Qt.LeftButton)
        capture(dlg, f"0313-press-{w.devicePixelRatio()}")
        QTest.mouseRelease(dlg.applyBtn, Qt.LeftButton)
        self.assertFalse(w.direct())
        self.assertEqual(
            w.d[0]["fades"], [[30, 30, 0, "linear"], [45, 45, 0, "smooth"]]
        )
        self.assertEqual(w.f, 36)
        dlg = open_fade(w)
        self.assertFalse(dlg.applyBtn.isEnabled())
        dlg.reset.click()
        self.assertTrue(dlg.applyBtn.isEnabled())
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertTrue(w.direct())

    def test_crossfade_gui(self):
        w = self.window(
            [dict(self.clip, length=90), dict(self.clip, start=60, length=90, track=1)]
        )
        w.seek(74)
        w.selectAllClips()
        w.line.lockTrack(1)
        self.assertFalse(w.fadeAction.isEnabled())
        w.line.lockTrack(1)
        dlg = open_fade(w)
        self.assertEqual(dlg.span, 30)
        self.assertTrue(dlg.applyBtn.isEnabled())
        QTest.qWait(120)
        capture(dlg, f"0313-cross-{w.devicePixelRatio()}")
        with patch.object(dlg.mix, "play") as play:
            dlg.listen.click()
            play.assert_called_once_with(dlg.plan, 60, 30)
        dlg.applyBtn.click()
        self.assertEqual(w.selection(), {0, 1})
        self.assertEqual(w.f, 74)
        self.assertEqual(len(w.undo), 1)
        w.apply("point", action="add", frame=74, note="切入音乐", color="gold")
        w.apply("point", action="add", frame=36, color="mint")
        QTest.qWait(450)
        capture(w, f"0313-editor-{w.devicePixelRatio()}")
        for _ in range(3):
            w.history(w.undo, w.redo)
        self.assertTrue(all("fades" not in c for c in w.d))

    def test_marker_gui(self):
        w = self.window([self.clip])
        w.seek(18)
        key_before = w.currentKey
        QTest.keyClick(w.line, Qt.Key_M)
        self.assertEqual(w.d.points, [[18, "", "sky"]])
        self.assertEqual(w.currentKey, key_before)
        w.seek(75)
        QTest.keyClick(w.line, Qt.Key_M)
        QTest.keyClick(w.line, Qt.Key_M)
        wait(lambda: w.rail.current is not None,2000)
        self.assertIsNone(QApplication.activeModalWidget())
        dlg = w.rail.current
        dlg.note.setText("副歌 · <节拍>")
        dlg.at.setValue(18)
        self.assertFalse(dlg.applyBtn.isEnabled())
        dlg.at.setValue(74)
        dlg.color.setCurrentIndex(3)
        QTest.qWait(80)
        capture(dlg, f"0313-points-{w.devicePixelRatio()}")
        dlg.applyBtn.click()
        QTest.qWait(60)
        self.assertEqual(w.d.points[1], [74, "副歌 · <节拍>", "rose"])
        w.line.setFocus()
        QTest.keyClick(w.line, Qt.Key_M, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(w.f, 74)
        QTest.keyClick(w.line, Qt.Key_M, Qt.ShiftModifier)
        self.assertEqual(w.f, 18)
        pt = QPoint(w.line.x(74), 19)
        QTest.mouseClick(w.line, Qt.LeftButton, pos=pt)
        self.assertEqual(w.f, 74)
        QTest.mouseDClick(w.line, Qt.LeftButton, pos=pt)
        wait(lambda: w.rail.current is not None,2000)
        self.assertIsNone(QApplication.activeModalWidget())
        dlg = w.rail.current
        dlg.remove.click()
        QTest.qWait(60)
        self.assertEqual(len(w.d.points), 1)
        w.history(w.undo, w.redo)
        self.assertEqual(len(w.d.points), 2)
        w.search.setFocus()
        QTest.keyClicks(w.search, "m")
        self.assertEqual(w.search.text(), "m")
        self.assertEqual(len(w.d.points), 2)

    def test_marker_during_playback(self):
        w = self.window([dict(self.clip, length=125)])
        w.seek(5)
        w.play()
        wait(lambda: w.f >= 10, 8000)
        current = w.f
        w.line.quick_point()
        self.assertTrue(w.playing)
        self.assertEqual(w.d.points[0][0], current)
        wait(lambda: w.f >= current + 3, 3000)
        w.seek(w.f)
        self.assertFalse(w.playing)

    def test_marker_snap_and_cross_track(self):
        d = core.edit(
            [dict(self.clip, length=95)], "point", action="add", frame=35, note="吸附点"
        )
        d = core.edit(d, "fade", incoming=10, outgoing=6)
        w = self.window(d)
        line = w.line
        w.z = 4
        w.seek(8)
        line.setFocus()
        QTest.qWait(70)
        for enabled in (True, False):
            r = line.bounds(w.d[0])
            pt = QPoint(r.left() + 2, r.center().y())
            dest = pt + QPoint(34 * 4, 0)
            QTest.mousePress(line, Qt.LeftButton, pos=pt)
            QTest.mouseMove(line, dest)
            QTest.mouseRelease(line, Qt.LeftButton, pos=dest)
            self.assertEqual(w.d[0]["start"], 35 if enabled else 34)
            self.assertEqual(w.d[0]["fades"], d[0]["fades"])
            w.history(w.undo, w.redo)
            QTest.keyClick(line, Qt.Key_N)
        pt = line.bounds(w.d[0]).center()
        dest = pt + QPoint(34 * 4, -line.row)
        QTest.mousePress(line, Qt.LeftButton, pos=pt)
        QTest.mouseMove(line, dest)
        QTest.mouseRelease(line, Qt.LeftButton, pos=dest)
        self.assertEqual((w.d[0]["track"], w.d[0]["start"], w.f), (1, 35, 35))
        self.assertEqual(w.d.points, d.points)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, d)

    def test_floating_and_overshoot(self):
        w = self.window([self.clip])
        w.seek(105)
        w.line.quick_point()
        w.apply("set", length=75)
        dlg = open_points(w)
        dlg.list.setCurrentRow(0)
        self.assertFalse(dlg.locate.isEnabled())
        self.assertFalse(dlg.applyBtn.isEnabled())
        dlg.at.setValue(40)
        dlg.applyBtn.click()
        self.assertEqual(w.d.points[0][0], 40)
        QTest.qWait(60)
        panel = w.findChild(QDockWidget, "属性")
        panel.setFloating(True)
        panel.resize(282, 380)
        QTest.qWait(90)
        w.propScroll.ensureWidgetVisible(w.fadeButton, 0, 8)
        QTest.qWait(60)
        capture(panel, f"0313-float-{w.devicePixelRatio()}")
        self.assertEqual(w.propScroll.horizontalScrollBar().maximum(), 0)
        self.assertTrue(w.fadeButton.isEnabled())
        QTest.mouseClick(w.fadeButton, Qt.LeftButton)
        wait(lambda: w.rail.current is not None,2000)
        self.assertIsNone(QApplication.activeModalWidget())
        w.rail.current.reject()
        QTest.qWait(70)
        panel.setFloating(False)
        w.restoreState(w.defaultLayout)
        w.activateWindow()
        w.line.setFocus()
        QTest.qWait(70)
        self.assertFalse(panel.isFloating())
        self.assertEqual(w.d.points, [[40, "", "sky"]])

    def test_point_menu_and_layout(self):
        w = self.window([self.clip])
        w.seek(36)
        w.line.quick_point()

        def context():
            menu = QApplication.activePopupWidget()
            capture(menu, f"0313-menu-{w.devicePixelRatio()}")
            act = next((a for a in menu.actions() if a.text() == "编辑标记…"), None)
            if act:
                QTest.mouseClick(
                    menu, Qt.LeftButton, pos=menu.actionGeometry(act).center()
                )
            else:
                menu.close()

        QTimer.singleShot(80, context)
        QTest.mouseClick(w.line, Qt.RightButton, pos=QPoint(w.line.x(36), 20))
        wait(lambda: w.rail.current is not None,2000)
        self.assertIsNone(QApplication.activeModalWidget())
        w.rail.current.reject()
        QTest.qWait(70)
        for width, height in [(1366, 768), (1920, 1080), (2560, 1440)]:
            w.setFixedSize(width, height)
            QTest.qWait(80)
            dlg = open_points(w)
            dlg.note.setText("中文长标记" * 24)
            QTest.qWait(50)
            self.assertTrue(dlg.rect().contains(dlg.applyBtn.geometry()))
            dlg.reject()
            QTest.qWait(50)
            fade = open_fade(w)
            fade.fields[0].setValue(15)
            QTest.qWait(60)
            self.assertTrue(fade.rect().contains(fade.applyBtn.geometry()))
            fade.reject()
            QTest.qWait(50)
        self.assertEqual(len(w.undo), 1)

    def test_upgrade(self):
        path = self.root / "v8.lilier"
        out = self.root / "v9.lilier"
        core.save(path, core.edit([self.clip], "mark", side="in", frame=3))
        data = path.read_bytes()
        w = self.window([])
        w.read(path)
        w.line.quick_point()
        with patch(
            "app.QFileDialog.getSaveFileName",
            side_effect=[(str(path), ""), (str(out), "")],
        ):
            self.assertFalse(w.write())
            self.assertTrue(w.write())
        self.assertEqual(data, path.read_bytes())
        w.read(out)
        self.assertEqual(w.d.marks, [3, None])
        self.assertEqual(len(cue_points.rows(w.d)), 1)


if __name__ == "__main__":
    unittest.main()

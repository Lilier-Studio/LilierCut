"""Synthetic checks for the finishing pipeline and inspector integration."""

import json
import subprocess
import unittest

import cv2 as cv
import numpy as np
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import agent_api
import beat_analysis
import canvas
import core
import finishing as fx
import video_analysis as analysis
from bench_seek import wait
from test_v031 import EditorFixture
from test_audio_text import media
from sound_ui import open_points


def noop(*_):
    pass


def render(doc, at=0, n=1):
    args = core.command(doc, "-", 270, at, n, loop_frames=True)
    b = subprocess.check_output(args, timeout=35, **core.hidden())
    w, h = canvas.dimensions(doc, 270)
    return np.frombuffer(b, np.uint8).reshape(n, h, w, 3)


class Finishing(EditorFixture, unittest.TestCase):
    def test_color_math(self):
        image = np.array(
            [[[230, 60, 55, 129], [10, 50, 245, 70], [110, 110, 110, 255]]], np.uint8
        )
        result = fx.render(image, {"h0": 80})
        self.assertGreater(result[0, 0, 1], image[0, 0, 1])
        np.testing.assert_array_equal(result[0, 1:], image[0, 1:])
        np.testing.assert_array_equal(result[:, :, 3], image[:, :, 3])
        result = fx.render(image, {"c12": 80})
        self.assertGreater(result[0, 2, 0], 150)
        self.assertEqual(result[0, 2, 1], 110)
        low = fx.render(image, dict(angle0=0, power0=80))
        high = fx.render(image, dict(angle2=0, power2=80))
        self.assertGreater(low[0, 2, 0], high[0, 2, 0])
        warm = fx.render(image, dict(temp=40))
        self.assertGreater(warm[0, 2, 0], warm[0, 2, 2])

    def test_region_skin_and_portrait(self):
        pic = np.zeros((160, 200, 4), np.uint8)
        pic[:] = [195, 138, 107, 190]
        selected = fx.render(pic, dict(localLight=40, area=1, radius=25))
        np.testing.assert_array_equal(pic[0, 0], selected[0, 0])
        self.assertGreater(selected[80, 100, 0], pic[80, 100, 0])
        protect = fx.render(pic, dict(localLight=40, protect=1))
        self.assertLess(abs(int(protect[80, 100, 0]) - 195), 5)
        face = fx.render(pic, dict(fair=70, manual=1))
        self.assertGreater(face[80, 100, 0], 195)
        np.testing.assert_array_equal(face[0, 0], pic[0, 0])
        self.assertEqual(len(fx.faces(np.zeros((128, 128), np.uint8))), 0)
        pic[::2, ::2, :3] = 0
        blurred = fx.render(pic, dict(manual=1, mosaic=90))
        self.assertLess(blurred[63:85, 90:111, 0].std(), pic[63:85, 90:111, 0].std())

    def test_auto_match_quality(self):
        rng = np.random.default_rng(4)
        image = np.clip(rng.normal(66, 15, (96, 128, 4)), 0, 255).astype("uint8")
        rgb = image[:, :, :3]
        target = np.full_like(rgb, [150, 120, 85])
        auto = fx.render(image, fx.auto(rgb))
        self.assertGreater(auto[:, :, :3].mean(), rgb.mean())
        matched = fx.render(image, dict(match=fx.match(rgb, target), mix=100))
        self.assertGreater(matched[:, :, 0].mean(), matched[:, :, 2].mean() + 40)
        self.assertLess(
            fx.render(image, dict(noise=80))[:, :, 0].std(), image[:, :, 0].std()
        )
        self.assertGreater(
            fx.render(image, dict(detail=80))[:, :, 0].std(), image[:, :, 0].std()
        )

    def test_analysis_and_persistence(self):
        clip = dict(self.clip, length=20)
        data = analysis.analyze(clip, 30, noop, noop)
        self.assertEqual(len(data["track"]), 20)
        doc = core.edit(
            [clip],
            "finish",
            value=dict(data, shake=75, flicker=60, follow=1, temp=17),
            aspect="9:16",
        )
        self.assertEqual(core.format_version(doc), 19)
        self.assertNotIn("finish", clip)
        loaded = core.unpack(json.loads(json.dumps(core.pack(doc))))
        self.assertEqual(doc, loaded)
        self.assertEqual(canvas.aspect(doc), "9:16")
        full = render(doc, 0, 10)
        self.assertEqual(full.shape, (10, 480, 270, 3))
        self.assertLess(cv.absdiff(full[7], render(loaded, 7)[0]).mean(), 1)
        split = core.edit(doc, "split", frame=6)
        self.assertLess(cv.absdiff(full[7], render(split, 7)[0]).mean(), 1)
        for invalid in [
            dict(temp=105),
            dict(h0=True),
            dict(track=[[0]]),
            dict(flicker=5),
            dict(mix=50),
        ]:
            with self.assertRaises(ValueError):
                core.edit([clip], "finish", value=invalid)

    def test_shake_and_flicker(self):
        rng = np.random.default_rng(6)
        source = rng.integers(0, 170, (180, 320), dtype=np.uint8)
        moved = np.roll(source, 6, axis=1)
        shift = analysis.movement(source, moved)
        self.assertAlmostEqual(shift[0] * 320, 6, delta=0.5)
        rgba = cv.cvtColor(moved, cv.COLOR_GRAY2RGBA)
        out = analysis.transform(
            rgba,
            dict(
                first=0,
                origin=0,
                phase=0,
                step=100,
                shake=0,
                flicker=100,
                follow=0,
                track=[[0, 0, 1500, 0, 0]],
            ),
            0,
        )
        self.assertAlmostEqual(out[:, :, 0].mean() / moved.mean(), 1.15, delta=0.01)

    def test_optical_flow_export(self):
        source = core.edit([dict(self.clip, length=20)], "speed", value=50)
        doc = core.edit(
            source, "finish", value=dict(flow=1, noise=18, detail=22, c12=65)
        )
        full = render(doc, 0, 12)
        self.assertGreater(cv.absdiff(full[4], full[5]).mean(), 0.05)
        self.assertLess(cv.absdiff(full[5], render(doc, 5)[0]).mean(), 1)
        target = self.root / "flow-demo.mp4"
        subprocess.run(
            core.export_args(doc, target, 720, "libx264", start=0, count=12),
            timeout=60,
            check=True,
            **core.hidden(),
        )
        self.assertEqual(core.probe(target)["total"], 12)

    def beats(self):
        a = np.zeros((48000 * 4, 2), np.int16)
        for i in range(12000, len(a), 24000):
            a[i : i + 350] = 21500
        return media(self.root / "pulse.wav", a)

    def test_beats_and_agent(self):
        d = self.beats()
        cuts = beat_analysis.analyze(d, 0, 330, noop, noop)
        self.assertEqual(len(cuts), 8)
        for n, f in enumerate(cuts):
            self.assertLessEqual(abs(f - (7.5 + n * 15)), 1)
        self.assertFalse(beat_analysis.detect(np.zeros(16000), 30, 200, noop, noop))
        d = core.edit(d, "point", action="add", frame=cuts[0], note="已有")
        out = core.edit(d, "point", action="beats", frames=cuts)
        self.assertEqual(out.points[0][1], "已有")
        self.assertEqual(len(out.points), 8)
        path = self.root / "rhythm.lilier"
        core.save(path, d)
        session = agent_api.Session(path, allow_edit=True)
        plan = [dict(op="point", action="beats", frames=cuts)]
        session.transaction(session.revision, plan, True)
        self.assertEqual(session.doc, d)
        session.transaction(session.revision, plan, False)
        self.assertEqual(session.doc, out)

    def test_beats_ui(self):
        d = self.beats()
        w = self.window(d)
        page = open_points(w)
        page.beats.click()
        step = page.child
        step.scan.click()
        wait(lambda: step.task is None, 8000)
        self.assertEqual(step.list.count(), 8, step.status.text())
        step.list.item(0).setCheckState(Qt.Unchecked)
        step.applyBtn.click()
        self.assertEqual(len(w.d.points), 7)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, d)

    def test_inspector(self):
        w = self.window([])
        g = w.gradePanel
        w.filters.finishing.click()
        self.assertFalse(g.advanced.isEnabled())
        d = [self.clip]
        w.replace(d, None, d)
        w.seek(10)
        w.visuals.finishing.click()
        a = g.advanced
        self.assertEqual(a.section, "画质")
        self.assertIsNone(QApplication.activeModalWidget())
        a.fields["detail"].setValue(40)
        g.show_tool(1)
        a.nav.setCurrentIndex(2)
        a.selector.setCurrentIndex(1)
        pt = QPoint(a.plot.width() // 2, 23)
        QTest.mousePress(a.plot, Qt.LeftButton, pos=pt)
        QTest.keyClick(a.plot, Qt.Key_Escape)
        QTest.mouseRelease(a.plot, Qt.LeftButton, pos=pt)
        self.assertEqual(a.knobs[2].value(), 50)
        a.knobs[2].setValue(62)
        wait(lambda: a.applyBtn.isEnabled(), 6500)
        self.assertIsNotNone(w.view.gradeImage)
        w.rail.right.raise_()
        self.assertIsNone(w.view.gradeImage)
        g.dock.raise_()
        wait(lambda: a.applyBtn.isEnabled(), 6500)
        QTest.mousePress(a.compare, Qt.LeftButton)
        self.assertIsNone(w.view.gradeImage)
        QTest.mouseRelease(a.compare, Qt.LeftButton)
        self.assertIsNotNone(w.view.gradeImage)
        a.applyBtn.click()
        self.assertEqual(w.d[0]["finish"], dict(detail=40, c12=62))
        self.assertEqual(len(w.undo), 1)
        self.assertFalse(w.direct())
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, d)
        w.line.lockTrack(0)
        self.assertFalse(a.isEnabled())
        w.line.lockTrack(0)
        w.filters.finishing.click()
        self.assertEqual(a.section, "人像")
        a.fields["smooth"].setValue(34)
        QTest.keyClick(a, Qt.Key_Escape)
        self.assertIsNone(w.view.gradeImage)
        self.assertFalse(w.undo)

    def test_auto_ui(self):
        d = [dict(self.clip, length=25)]
        w = self.window(d)
        g = w.gradePanel
        g.show_tool(1)
        a = g.advanced
        a.analyze_color(None)
        wait(lambda: a.task is None, 8000)
        self.assertTrue(any(a.values[k] for k in fx.BASE))
        a.nav.setCurrentIndex(5)
        a.browse()
        a.child.path.setText(self.clip["path"])
        a.child.applyBtn.click()
        wait(lambda: a.task is None, 8000)
        self.assertEqual(len(a.values["match"]), 6)
        g.show_tool(2)
        a.fields["follow"].click()
        a.aspect.setCurrentIndex(1)
        a.analyze.click()
        wait(lambda: a.task is None, 10000)
        wait(lambda: a.applyBtn.isEnabled(), 8000)
        a.applyBtn.click()
        self.assertEqual(canvas.aspect(w.d), "9:16")
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, d)


if __name__ == "__main__":
    unittest.main()

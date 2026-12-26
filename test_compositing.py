"""End-to-end synthetic checks for source-time effects, tracking, and native editing."""

import json
from pathlib import Path
import subprocess as sp
import tempfile
import unittest

import numpy as np
import cv2 as cv
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import analysis_jobs
from bench_seek import wait
import color_lut
import core
from core import edit
import effects
import frame_ops
import masking
import motion
from preview import key_for, versions_for
import segmentation


def cube():
    lines = ["LUT_3D_SIZE 2"]
    for b in range(2):
        for g in range(2):
            for r in range(2):
                lines.append(f"{b} {g} {r}")
    return color_lut.parse("\n".join(lines))


def pixels(doc, start=0, n=1):
    data = sp.check_output(
        core.command(doc, "-", 270, start, n, loop_frames=True), **core.hidden()
    )
    return np.frombuffer(data, np.uint8).reshape(n, 270, 480, 3)


def decode(path):
    cap = cv.VideoCapture(str(path))
    try:
        frames = []
        while True:
            ok, a = cap.read()
            if not ok:
                return np.stack(frames)
            frames.append(a[:, :, ::-1])
    finally:
        cap.release()


class Compositing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        src = cls.root / "追踪测试.mp4"
        frames = []
        for i in range(16):
            a = np.full((270, 480, 3), [0, 245, 0], np.uint8)
            x = 120 + i * 4
            cv.rectangle(a, (x - 40, 66), (x + 49, 180), (215, 24, 60), -1)
            cv.circle(a, (x, 126), 13, (249, 251, 255), -1)
            cv.drawMarker(a, (x, 126), (16, 19, 23), cv.MARKER_CROSS, 17, 3)
            frames.append(a)
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-s",
                "480x270",
                "-pix_fmt",
                "rgb24",
                "-r",
                "30",
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(src),
            ],
            input=np.stack(frames).tobytes(),
            check=True,
            **core.hidden(),
        )
        cls.video = [core.probe(src)]
        cls.png = cls.root / "标签.png"
        cls.png.write_bytes(
            cv.imencode(".png", np.full((60, 120, 4), [15, 231, 247, 255], np.uint8))[
                1
            ].tobytes()
        )

    def test_registry_and_gpu(self):
        rng = np.random.default_rng(20)
        a = rng.integers(0, 256, (96, 160, 4), dtype=np.uint8)
        looks = set()
        for spec in effects.STUDIO:
            row = dict(type=spec.id, params={})
            if spec.id == "look.cube":
                row["cube"] = cube()
            x = frame_ops.apply(a, row, 0)
            self.assertEqual(x.shape, a.shape)
            self.assertFalse(np.array_equal(a, x), spec.name)
            if spec.id.startswith("look."):
                looks.add(x.tobytes())
            self.assertTrue(
                np.array_equal(a, frame_ops.apply(a, row, 7, params=dict(mix=0)))
            )
        self.assertGreaterEqual(len(looks), 41)
        img = cv.resize(a[:, :, :3], (480, 270))
        cpu = color_lut.transform(img, "look.cube", cube(), False)
        gpu = color_lut.transform(img, "look.cube", cube())
        self.assertLessEqual(int(cv.absdiff(cpu, gpu).max()), 1)
        np.testing.assert_allclose(cpu, img[:, :, ::-1], atol=1)
        with self.assertRaises(ValueError):
            color_lut.parse("LUT_3D_SIZE 65\n0 0 0")

    def test_alpha_at_warped_edges(self):
        a = np.zeros((108, 192, 4), np.uint8)
        a[30:80, 50:140] = [255, 140, 80, 255]
        layer = dict(self.video[0], angle=27)
        result = motion.warp(a, dict(layers=[layer], layer=layer), 0)
        edge = (result[:, :, 3] > 0) & (result[:, :, 3] < 255)
        self.assertTrue(edge.any())
        self.assertLessEqual(
            np.abs(result[edge, :3].astype(int) - [255, 140, 80]).max(), 1
        )
        a[:, :96] = [255, 0, 0, 255]
        a[:, 96:] = [0, 255, 0, 0]
        a[:, 95] = [0, 255, 0, 0]
        out = frame_ops.apply(a, dict(type="studio.split"), 0)
        self.assertEqual(out[:, :, 1].max(), 0)

    def test_all_studio_effects_in_ffmpeg(self):
        d = self.video
        count = 0
        for spec in effects.STUDIO:
            if spec.id.startswith("studio."):
                count += 1
                d = edit(d, "effect_add", type_id=spec.id)
        self.assertGreaterEqual(count, 35)
        both = pixels(d, 4, 2)
        self.assertFalse(np.array_equal(both, pixels(self.video, 4, 2)))
        np.testing.assert_array_equal(both[1], pixels(d, 5)[0])

    def test_lut_range_and_export(self):
        d = edit(self.video, "effect_add", type_id="look.cube", cube=cube())
        row = d[0]["fx"][0]
        d = edit(d, "effect_param", instance=row["id"], key="mix", value=45)
        k = effects.channel(row, effects.BY_ID[row["type"]].parameters[0])
        for f, v in ((0, 15), (15, 85)):
            d = edit(d, "key", frame=f, value=v, channel=k)
        base = pixels(d, 0, 16)
        self.assertGreater(base[0, 100, 102, 0], base[0, 100, 102, 2])
        self.assertLess(base[-1, 100, 166, 0], base[-1, 100, 166, 2])
        d = edit(d, "layer", kind="adjustment", track=1, start=2, length=12)
        for name in ("rgb", "glow"):
            d = edit(d, "effect_add", 1, type_id="studio." + name)
            d = edit(d, "effect_span", 1, instance=d[1]["fx"][-1]["id"], span=[2, 9])
        v = pixels(d, 0, 16)
        np.testing.assert_array_equal(pixels(d, 6, 4), v[6:10])
        for f in range(16):
            error = cv.absdiff(v[f], base[f]).mean()
            self.assertTrue(error > 2 if 4 <= f < 11 else error < 1, (f, error))
        self.compare(d, "lut")

    def compare(self, d, name):
        out = self.root / (name + ".mp4")
        prev = self.root / (name + ".mkv")
        sp.run(core.export_args(d, out, 720, quality=16), check=True, **core.hidden())
        sp.run(core.command(d, prev, 720, preview=True), check=True, **core.hidden())
        a, b = decode(out), decode(prev)
        self.assertEqual(len(a), core.duration(d))
        self.assertEqual(a.shape, b.shape)
        delta = np.abs(a.astype("f") - b).mean((1, 2, 3))
        print(name, "preview vs export MAE", float(delta.max()))
        self.assertLess(delta.max(), 3)

    def test_masks_and_chroma(self):
        bg = dict(core.probe(self.png), track=0, length=16)
        d = edit(
            [bg, dict(self.video[0], track=1)],
            "masks",
            1,
            value=[dict(type="key", colors=["#00ff00", "#00f500"])],
        )
        v = pixels(d)[0]
        self.assertGreater(v[95, 44, 0], 200)
        self.assertGreater(v[103, 133, 0], 170)
        self.assertLess(v[103, 133, 1], 70)

        def path(dx):
            return [
                [x + dx, y, x + dx - 50, y, x + dx + 50, y]
                for x, y in [(80, 100), (340, 120), (360, 805), (80, 900)]
            ]

        mask = dict(
            type="pen",
            points=path(0),
            feather=20,
            keys={"0": dict(points=path(0)), "15": dict(points=path(540))},
        )
        d = edit(self.video, "masks", value=[mask])
        v = pixels(d, 0, 16)
        self.assertGreater(v[0, 120, 125].max(), 100)
        self.assertLess(v[15, 120, 125].max(), 10)
        self.assertGreater(v[15, 120, 365].max(), 100)
        self.assertTrue(np.array_equal(v[9:11], pixels(d, 9, 2)))
        for kind in (
            "circle",
            "rect",
            "round",
            "line",
            "band",
            "ellipse",
            "heart",
            "star",
        ):
            m = masking.at_frame(dict(type=kind), 0)
            a = masking.shape(m, 256, 144, None, [], 0)
            self.assertGreater(a.mean(), 10)
            self.assertLess(a.mean(), 250)
        track = edit(self.video, "layer", track=1, start=0, length=16, kind="shape")
        track = edit(track, "masks", value=[dict(type="track", layer_index=1)])
        img = pixels(track)[0]
        self.assertLess(img[1, 1].max(), 10)
        self.assertGreater(img[135, 240].max(), 200)

    def tracked(self):
        t = analysis_jobs.follow(
            self.video,
            0,
            0,
            0,
            15,
            [[250, 467]],
            "point",
            15,
            46,
            lambda *_: None,
            lambda: None,
        )
        self.assertGreater(t["samples"]["15"]["confidence"], 0.7)
        self.assertAlmostEqual(t["samples"]["15"]["matrix"][0][2], 240, delta=5)
        d = edit(self.video, "tracker", tracker="target", value=t)
        d = edit(d, "layer", kind="null", start=0, length=16, track=1)
        d = edit(d, "bind", 1, target=0, tracker="target", keep=False)
        d = edit(d, "layer", kind="title", start=0, length=16, track=2, text="Lilier")
        d = edit(d, "set", 2, x=-280, y=175)
        d = edit(
            d, "add", path=str(self.png), track=3, length=16, x=68, y=-120, scale=10
        )
        for i in (2, 3):
            d = edit(d, "bind", i, target=1, frame=0)
        return d

    def test_tracking_parent_and_roundtrip(self):
        d = self.tracked()
        for i in (2, 3):
            for f in (0, 7, 15):
                pos = motion.world(d, d[i], f)
                self.assertAlmostEqual(pos[0, 2] - d[i]["x"], 16 * f, delta=5)
                self.assertAlmostEqual(pos[1, 2], d[i]["y"], delta=3)
        with self.assertRaises(ValueError):
            edit(d, "bind", 0, target=3)
        b = edit(d, "bake", 2)
        self.assertEqual(len(b[2]["motion"]), 16)
        u = edit(d, "unbind", 3, frame=7)
        self.assertAlmostEqual(u[3]["x"], 180, delta=5)
        self.assertEqual(edit(d, "duplicate", 0)[4]["start"], 16)
        d = edit(d, "effect_add", type_id="look.cube", cube=cube())
        d = edit(
            d,
            "masks",
            value=[
                dict(type="ellipse", tracker="target", feather=24, stroke=8, shadow=30)
            ],
        )
        d = edit(d, "effect_add", 2, type_id="studio.glow")
        path = self.root / "roundtrip.lilier"
        core.save(path, d)
        loaded = core.check(core.unpack(json.loads(path.read_text())))
        self.assertEqual(d, loaded)
        self.assertEqual(core.format_version(loaded), 17)
        v = pixels(loaded, 0, 16)
        np.testing.assert_array_equal(v[6:9], pixels(d, 6, 3))
        for x, y, channel in [(170, 179, 1), (257, 105, 0)]:
            self.assertGreater(
                v[0, y - 12 : y + 12, x - 21 : x + 21, channel].max(), 185
            )
            self.assertGreater(
                v[-1, y - 12 : y + 12, x + 39 : x + 81, channel].max(), 185
            )
        self.compare(loaded, "tracking")

    def test_plane_and_time_mapping(self):
        p = [[0, 0], [100, 0], [100, 100], [0, 100]]
        q = [[5, 3], [91, 5], [126, 110], [-4, 100]]
        mat = motion.sample(p, q, [1] * 4, "plane")["matrix"]
        self.assertFalse(np.allclose(mat[2], [0, 0, 1]))
        np.testing.assert_allclose(
            cv.perspectiveTransform(np.array([p], "f"), np.array(mat))[0], q, atol=0.01
        )
        with self.assertRaises(ValueError):
            motion.sample(p[:3], q[:3], [1] * 3, "plane")
        masks = {
            str(i): masking.encode(np.full((4, 4), i * 16, np.uint8)) for i in range(16)
        }
        d = edit(self.video, "masks", value=[dict(type="ai", frames=masks)])
        r = edit(d, "reverse")
        self.assertLess(pixels(r, 15)[0].max(), 5)
        self.assertGreater(pixels(r, 0)[0].max(), 200)
        fast = edit(d, "speed", value=200)
        self.assertTrue(np.array_equal(pixels(fast, 3), pixels(d, 6)))
        trim = edit(d, "trim", left=2, right=12)
        self.assertTrue(np.array_equal(pixels(trim, 3), pixels(d, 3)))
        self.assertNotEqual(
            key_for(d, 0, 4, 270, versions_for(d)),
            key_for(r, 0, 4, 270, versions_for(r)),
        )

    def test_editor_draft_and_binding(self):
        from app import Editor
        from studio_workspace import Studio

        w = Editor(self.root)
        w.setFixedSize(1366, 768)
        w.show()
        w.activateWindow()
        w.replace(self.video, None, self.video)
        dlg = None
        try:
            wait(lambda: w.view.img is not None)
            w.filters.reveal()
            wait(lambda: bool(w.filters.icons))
            w.filters.search.setText("桃花粉")
            QTest.keyClick(w.filters.search, Qt.Key_Return)
            self.assertEqual(len(w.d[0]["fx"]), 1)
            wait(lambda: w.currentKey in w.ram)
            w.history(w.undo, w.redo)
            self.assertEqual(w.d, self.video)
            dlg = Studio(w)
            dlg.open()
            wait(lambda: dlg.ready)
            QTest.mouseClick(dlg.add, Qt.LeftButton)
            for v in ([120, 200], [480, 220], [450, 800], [125, 800]):
                xy = dlg.canvas.pt(v).toPoint()
                QTest.mousePress(dlg.canvas, Qt.LeftButton, pos=xy)
                QTest.mouseMove(dlg.canvas, xy + QPoint(15, 3))
                QTest.mouseRelease(dlg.canvas, Qt.LeftButton, pos=xy + QPoint(15, 3))
            self.assertEqual(len(dlg.current()["points"]), 4)
            dlg.fields["feather"].setValue(16)
            dlg.toggle_key()
            dlg.clock.setValue(10)
            wait(lambda: dlg.ready)
            xy = dlg.canvas.pt([120, 200]).toPoint()
            QTest.mousePress(dlg.canvas, Qt.LeftButton, pos=xy)
            QTest.mouseMove(dlg.canvas, xy + QPoint(60, 5))
            QTest.mouseRelease(dlg.canvas, Qt.LeftButton, pos=xy + QPoint(60, 5))
            self.assertEqual(set(dlg.current()["keys"]), {"0", "10"})
            dlg.result.setChecked(True)
            wait(lambda: dlg.ready)
            dlg.tabs.setCurrentIndex(1)
            wait(lambda: dlg.ready)
            QTest.mouseClick(
                dlg.canvas, Qt.LeftButton, pos=dlg.canvas.pt([333, 467]).toPoint()
            )
            dlg.dest.setCurrentIndex(1)
            QTest.mouseClick(dlg.both, Qt.LeftButton)
            wait(lambda: dlg.task is None, 30000)
            self.assertEqual(len(dlg.track()["samples"]), 16)
            wait(lambda: dlg.ready)
            dlg.analyze(2)
            wait(lambda: dlg.task is None and dlg.ready)
            self.assertEqual(
                (dlg.f, dlg.clock.value(), dlg.slider.value()), (11, 11, 11)
            )
            dlg.commit()
            self.assertEqual(w.d[-1]["kind"], "null")
            self.assertIn("parent", w.d[-1])
            self.assertIn("masks", w.d[0])
            w.history(w.undo, w.redo)
            self.assertEqual(w.d, self.video)
            w.history(w.redo, w.undo)
            self.assertEqual(w.d[-1]["kind"], "null")
            dlg = Studio(w)
            dlg.open()
            wait(lambda: dlg.ready)
            dlg.clock.setValue(5)
            wait(lambda: dlg.ready)
            self.assertFalse(dlg.save.isEnabled())
            self.assertEqual(
                dlg.current()["points"],
                masking.at_frame(w.d[0]["masks"][0], 5)["points"],
            )
            dlg.remove_mask()
            QTest.keyClick(dlg, Qt.Key_Escape)
            self.assertIn("masks", w.d[0])
        finally:
            if dlg and dlg.task:
                dlg.cancel_task()
                wait(lambda: dlg.task is None)
            w.saved = w.d
            w.close()
            w.deleteLater()
            self.app.processEvents()

    def test_prompt_validation(self):
        for box in ([0, 1, 0, 2], [3, 1, -1, 900], [1, 3, 4, 1500]):
            with self.assertRaises(ValueError):
                segmentation.prompts(dict(targets=[dict(box=box)]))
        self.assertEqual(
            segmentation.prompts(dict(targets=[dict(box=[1, 2, 4, 6])]))[0]["points"],
            [],
        )
        with self.assertRaises(ValueError):
            segmentation.VisionProvider("http://localhost", "demo")


if __name__ == "__main__":
    unittest.main()

"""Synthetic transition and protocol regressions. No external plug-in or media needed."""

import io
import json
import struct
import subprocess
import unittest
from copy import deepcopy
from unittest.mock import patch

import av
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import ai_edit
import core
import host_protocol
import transitions as tx
from bench_seek import wait
from crossfade_worker import Crossfade
from frame_host import FrameHost
from plugin_ui import PluginCheck
from preview import decode, key_for, versions_for
from test_v031 import EditorFixture
from test_v039 import rgb, still
from test_workspace import capture
from transition_ui import open_transition


def apply(doc, kind="dissolve", **kw):
    return core.edit(
        doc, "transition", indices=list(reversed(range(len(doc)))), kind=kind, **kw
    )


class Revision(EditorFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.run_clips = []
        for i, color in enumerate(("red", "blue", "green", "yellow")):
            path = cls.root / (color + ".mp4")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color={color}:s=320x180:r=30:d=1",
                    "-c:v",
                    "libx264",
                    str(path),
                ],
                check=True,
            )
            cls.run_clips.append(dict(core.probe(path), start=i * 30))

    def test_batch_rollback(self):
        original = deepcopy(self.run_clips)
        for bad in [
            {"track": 1},
            {"start": 61},
            {"kind": "audio"},
            {"group": 2},
            {"speed": 150},
        ]:
            doc = deepcopy(original)
            doc[2].update(bad)
            before = deepcopy(doc)
            with self.assertRaises(ValueError):
                apply(doc)
            self.assertEqual(doc, before)
        for bad in [{"frames": 31}, {"ease": "script"}, {"ease": True}, {"replace": 1}]:
            with self.assertRaises(ValueError):
                apply(original, **bad)
        self.assertEqual(original, self.run_clips)

    def test_batch_existing(self):
        d = core.edit(self.run_clips, "transition", indices=[1, 2], kind="doors")
        changed = apply(d, "push_right", replace=False, ease="smooth")
        self.assertEqual(
            [c[tx.OUT]["kind"] for c in changed[:-1]],
            ["push_right", "doors", "push_right"],
        )
        self.assertEqual(d[1][tx.OUT], changed[1][tx.OUT])
        replaced = apply(changed, "dip_white", replace=True)
        self.assertEqual([c[tx.OUT]["kind"] for c in replaced[:-1]], ["dip_white"] * 3)
        self.assertEqual(apply(replaced, "remove"), self.run_clips)
        self.assertEqual(apply(d, "remove"), self.run_clips)

    def test_version_and_cache(self):
        linear = apply(self.run_clips)
        self.assertEqual(core.pack(linear)["version"], 5)
        self.assertEqual(core.pack(apply(self.run_clips, "dip_black"))["version"], 6)
        smooth = apply(linear, ease="smooth", replace=True)
        self.assertEqual(core.pack(smooth)["version"], 6)
        path = self.root / "v6.lilier"
        core.save(path, smooth)
        self.assertEqual(core.check(core.unpack(json.loads(path.read_text()))), smooth)
        versions = versions_for(linear)
        for start in (0, 25, 60):
            self.assertEqual(
                key_for(linear, start, 5, 180, versions)
                == key_for(smooth, start, 5, 180, versions),
                start == 0,
            )
        self.assertEqual(apply(smooth, replace=True), linear)
        self.assertEqual(apply(smooth), smooth)
        for bad in (None, [], 10, "invalid"):
            invalid = deepcopy(smooth)
            invalid[1][tx.OUT]["ease"] = bad
            with self.assertRaises(ValueError):
                core.check(invalid)

    def test_ease_pixels(self):
        for ease, expected in {
            "in": 16,
            "out": 111,
            "linear": 64,
            "smooth": 40,
        }.items():
            d = apply(self.run_clips[:2], frames=17, ease=ease)
            self.assertAlmostEqual(rgb(still(d, 26))[2], expected, delta=8)
            self.assertGreater(rgb(still(d, 22))[0], 240)
            self.assertGreater(rgb(still(d, 38))[2], 240)

    def test_upgrade_v5_and_undo(self):
        src = self.root / "legacy-v5.lilier"
        dest = self.root / "eased-v6.lilier"
        original = apply(self.run_clips)
        core.save(src, original)
        data = src.read_bytes()
        w = self.window([])
        w.read(src)
        w.selectAllClips()
        self.assertTrue(
            w.apply("transition", kind="push_up", ease="smooth", replace=True)
        )
        with patch(
            "app.QFileDialog.getSaveFileName",
            side_effect=[("", ""), (str(src), ""), (str(dest), "")],
        ):
            self.assertFalse(w.write())
            self.assertFalse(w.write())
            self.assertTrue(w.write())
        self.assertEqual(src.read_bytes(), data)
        self.assertEqual(json.loads(dest.read_text())["version"], 6)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, original)
        self.assertTrue(w.changed())

    def test_push_moves_pixels(self):
        # A shifted landmark distinguishes a push from a wipe over a static picture.
        from PySide6.QtGui import QColor, QImage

        img = QImage(320, 180, QImage.Format_RGB32)
        img.fill(Qt.red)
        for x in range(200, 240):
            for y in range(70, 110):
                img.setPixelColor(x, y, QColor(Qt.green))
        path = self.root / "marker.png"
        self.assertTrue(img.save(str(path)))
        doc = [dict(core.probe(path), length=30), self.run_clips[1]]
        frame = still(apply(doc, "push_left"), 30)
        self.assertGreater(rgb(frame, 60, 90)[1], 235)
        self.assertGreater(rgb(frame, 220, 90)[2], 235)
        self.assertGreater(rgb(still(apply(doc, "wipe_left"), 30), 60, 90)[0], 235)

    def test_segment_export(self):
        doc = apply(self.run_clips, "push_down", frames=19, ease="out")
        doc = core.edit(
            doc,
            "transition",
            indices=[1, 2],
            kind="dip_white",
            frames=13,
            ease="smooth",
        )
        out = self.root / "mixed.mp4"
        subprocess.run(core.export_args(doc, out, 720), check=True, timeout=35)
        with av.open(str(out)) as movie:
            count = 0
            for i, frame in enumerate(movie.decode(video=0)):
                if i in (25, 30, 57, 60, 66, 91):
                    ref = rgb(still(doc, i), 160, 90)
                    image = frame.to_rgb()
                    plane = image.planes[0]
                    pos = 360 * plane.line_size + 640 * 3
                    pixel = bytes(plane)[pos : pos + 3]
                    self.assertLess(
                        max(abs(x - y) for x, y in zip(ref, pixel)), 12, (i, ref, pixel)
                    )
                count += 1
            self.assertEqual(count, 120)
        cache = self.root / "segment.mkv"
        subprocess.run(
            core.command(doc, cache, 180, 27, 8, preview=True), timeout=10, check=True
        )
        frames = list(decode(cache, 0, 8))
        self.assertEqual(len(frames), 8)
        for i, (img, _) in enumerate(frames):
            ref = still(doc, 27 + i)
            self.assertLess(max(abs(a - b) for a, b in zip(rgb(img), rgb(ref))), 10)

    def test_transition_gallery_renderers(self):
        """Every new cut has clean endpoints and deterministic partial renders."""
        kinds = [k for k in tx.KINDS if k not in tx.CLASSIC]
        self.assertEqual(len(kinds), 20)
        pair = [dict(self.clip, start=i * 30, length=30, src=i * 70) for i in range(2)]

        def render(doc, start, count):
            args = core.command(doc, "-", 270, start, count, loop_frames=True)
            return subprocess.check_output(
                core.graph_args(args, self.root / "tx.ffgraph"), timeout=15
            )

        frame = 480 * 270 * 3
        # Compare against the same premultiplied RGB pipeline as a plain dissolve.
        # A direct YUV cut takes a different colour conversion path.
        original = render(apply(pair, "dissolve", frames=9), 26, 9)
        samples = set()
        for kind in kinds:
            with self.subTest(kind=kind):
                doc = apply(pair, kind, frames=9, ease="smooth")
                self.assertEqual(core.check(core.unpack(core.pack(doc))), doc)
                data = render(doc, 26, 9)
                self.assertEqual(len(data), 9 * frame)
                self.assertTrue(data[:frame] == original[:frame])
                self.assertTrue(data[-frame:] == original[-frame:])
                self.assertTrue(data[3 * frame : 5 * frame] == render(doc, 29, 2))
                samples.add(data[3 * frame : 4 * frame])
        self.assertEqual(len(samples), len(kinds))

    def test_ai_rhythm(self):
        d = core.edit(
            self.run_clips, "transition", indices=[1, 2], kind="doors", frames=9
        )
        ids = (0, 1, 2, 3)
        plan = ai_edit.recipe("cut_rhythm", d, ids, {})
        self.assertEqual(len(plan["steps"]), 2)
        result = ai_edit.propose(d, ids, plan)
        self.assertEqual(result.document[1][tx.OUT], d[1][tx.OUT])
        self.assertEqual(result.document[0][tx.OUT]["ease"], "smooth")
        self.assertEqual(result.document[0][tx.OUT]["frames"], 7)
        with self.assertRaises(ValueError):
            ai_edit.recipe("cut_rhythm", result.document, ids, {})
        plan["steps"][0]["ease"] = "invalid"
        with self.assertRaises(ValueError):
            ai_edit.propose(d, ids, plan)

    def test_batch_gui_loop(self):
        d = core.edit(self.run_clips, "transition", indices=[0, 1], kind="doors")
        w = self.window(d)
        w.seek(60)
        w.selectAllClips()
        dlg = open_transition(w)
        self.assertEqual(dlg.cut.currentIndex(), 1)
        dlg.kind.setCurrentIndex(dlg.kind.findData("push_right"))
        dlg.ease.setCurrentIndex(dlg.ease.findData("smooth"))
        self.assertIn("2 处", dlg.applyBtn.text())
        dlg.loop.click()
        wait(lambda: dlg.loopTimer.isActive(), 5000)
        wait(lambda: dlg.slider.value() > dlg.slider.minimum(), 2000)
        self.assertEqual(w.f, 60)
        self.assertFalse(w.undo)
        capture(w, f"0310-loop-{w.devicePixelRatio()}")
        dlg.cut.setCurrentIndex(0)
        self.assertFalse(dlg.loopTimer.isActive())
        self.assertIn("保留原转场", dlg.status.text())
        dlg.replace.click()
        self.assertIn("3 处", dlg.applyBtn.text())
        dlg.frames.setValue(31)
        self.assertFalse(dlg.applyBtn.isEnabled())
        dlg.frames.setValue(17)
        wait(lambda: w.view.transitionImage is not None)
        capture(w, f"0310-batch-{w.devicePixelRatio()}")
        QTest.mouseClick(dlg.applyBtn, Qt.LeftButton)
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.selection(), set(range(4)))
        self.assertEqual(w.f, 60)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, d)
        w.history(w.redo, w.undo)
        self.assertEqual(len(list(tx.links(w.d))), 3)
        dlg = open_transition(w)
        dlg.remove.click()
        self.assertEqual(w.d, self.run_clips)

    def test_loop_cancel(self):
        w = self.window(self.run_clips)
        w.selectAllClips()
        dlg = open_transition(w)
        dlg.loop.click()
        dlg.loop.click()
        self.assertFalse(dlg.looping)
        self.assertNotIn("txLoop", w.jobs)
        dlg.loop.click()
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertNotIn("txLoop", w.jobs)
        self.assertFalse(w.undo)
        self.assertEqual(w.d, self.run_clips)

    def test_ai_gui_and_lock(self):
        w = self.window(self.run_clips)
        w.selectAllClips()
        w.seek(60)
        w.aiAction.trigger()
        dlg = w.assistant
        dlg.mode.setCurrentIndex(dlg.mode.findData("cut_rhythm"))
        dlg.generate.click()
        self.assertEqual(len(dlg.proposal.lines), 3)
        self.assertIn("重复尾 4 / 首 3 帧", dlg.steps.item(0).text())
        self.assertFalse(w.undo)
        wait(lambda: all(not item.pixmap().isNull() for item in dlg.images), 5000)
        capture(dlg, f"0310-rhythm-{w.devicePixelRatio()}")
        dlg.applyBtn.click()
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(len(list(tx.links(w.d))), 3)
        dlg = open_transition(w)
        dlg.replace.click()
        dlg.kind.setCurrentIndex(dlg.kind.findData("dip_black"))
        w.line.lockTrack(0)
        dlg.applyBtn.click()
        self.assertEqual(len(w.undo), 1)
        self.assertTrue(dlg.isVisible())
        dlg.stop_preview()

    def test_protocol_rejection(self):
        header = {
            "v": 1,
            "seq": 1,
            "op": "render",
            "id": host_protocol.PLUGIN,
            "w": 2,
            "h": 1,
            "stride": 8,
            "frame": 0,
            "length": 3,
            "reverse": False,
        }
        for edit in (
            {"id": "test.dll"},
            {"path": "x"},
            {"w": True},
            {"stride": 7},
            {"v": 2},
            {"frame": 3},
            {"length": 121},
            {"reverse": 1},
            {"h": 9999},
        ):
            with self.assertRaises(ValueError):
                host_protocol.validate({**header, **edit})
        hello = host_protocol.packet({"seq": 0, "v": 1, "op": "describe"})
        for block in (
            b"x",
            struct.pack(">I", 2049),
            host_protocol.packet(header, bytes(16)),
            hello + host_protocol.packet(header, b"short"),
            hello + host_protocol.packet(header, bytes(16)) * 2,
        ):
            with self.assertRaises(ValueError):
                host_protocol.serve(io.BytesIO(block), io.BytesIO(), Crossfade)

    def test_worker_frames_and_restart(self):
        worker = FrameHost()
        self.addCleanup(worker.stop)
        messages = []
        images = []
        worker.failed.connect(messages.append)
        worker.rendered.connect(images.append)
        worker.start()
        wait(lambda: worker.descriptor is not None, 3000)
        self.assertEqual(worker.descriptor["inputs"], 2)
        a = bytes((128, 0, 0, 128)) * 57600
        b = bytes((0, 0, 240, 240)) * 57600
        with self.assertRaises(ValueError):
            worker.render(a, b[:-1], 320, 180, 0, 5)
        worker.render(a, b, 320, 180, 1, 5)
        with self.assertRaises(ValueError):
            worker.render(a, b, 320, 180, 2, 5)
        wait(lambda: bool(images), 5000)
        self.assertEqual(images[0], bytes((96, 0, 60, 156)) * 57600)
        worker.process.kill()
        wait(lambda: bool(messages), 3000)
        self.assertIsNone(worker.process)
        worker.start()
        wait(lambda: worker.descriptor is not None, 3000)
        worker.render(a, b, 320, 180, 0, 5, True)
        wait(lambda: len(images) == 2, 3000)
        self.assertEqual(images[1], b)
        worker.render(a, b, 320, 180, 2, 5)
        worker.deadline.timeout.emit()
        self.assertIn("超时", messages[-1])
        self.assertIsNone(worker.process)

    def test_host_ui(self):
        w = self.window([])
        dlg = PluginCheck(w)
        dlg.open()
        dlg.selftest.click()
        dlg.stop.click()
        self.assertIsNone(dlg.host.process)
        self.assertIn("取消", dlg.status.text())
        dlg.selftest.click()
        wait(lambda: dlg.host.process is None, 5000)
        self.assertIn("4/4", dlg.status.text())
        self.assertFalse(w.undo)
        capture(dlg, f"0310-host-{w.devicePixelRatio()}")
        dlg.reject()


if __name__ == "__main__":
    unittest.main()

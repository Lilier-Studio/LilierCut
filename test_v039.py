"""Real FFmpeg and native UI, with synthetic media and non-executable PE header fixtures."""

import hashlib
import json
import struct
import subprocess
import unittest
from copy import deepcopy
from unittest.mock import patch

import av
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import ai_edit
import core
import dialogue
import plugin_probe
import transitions as tx
from bench_seek import wait
from dialogue_ui import open_dialogue
from plugin_ui import PluginCheck
from preview import decode, key_for, versions_for
from test_v031 import EditorFixture
from test_workspace import capture
from transition_ui import open_transition


def add(doc, kind="dissolve", frames=11, align="center", ids=(0, 1)):
    return core.edit(
        doc,
        "transition",
        indices=list(ids),
        kind=kind,
        frames=frames,
        align=align,
        inside=False,
    )


def still(d, f):
    data = subprocess.check_output(core.command(d, "-", 180, f, 1), timeout=10)
    return QImage.fromData(data)


def rgb(image, x=30, y=40):
    return image.pixelColor(x, y).getRgb()[:3]


def header(machine=0x8664, marker=True):
    # Only headers and an optional named resource type. No entrypoint, no code.
    data = bytearray(1024)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 128)
    data[128:132] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", data, 132, machine, 1, 0, 0, 0, 240, 0x2000)
    struct.pack_into("<H", data, 152, 0x20B)
    struct.pack_into("<III", data, 404, 4096, 512, 512)
    if marker:
        struct.pack_into("<I", data, 260, 16)
        struct.pack_into("<II", data, 280, 4096, 100)
        struct.pack_into("<HHI", data, 524, 1, 0, 0x80000020)
        struct.pack_into("<H8s", data, 544, 4, "PiPL".encode("utf-16-le"))
    return data


class Revision(EditorFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pair = []
        for i, color in enumerate(("red", "blue")):
            path = cls.root / (color + ".mp4")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color={color}:s=320x180:d=2:r=30",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=f={330 + i * 100}:d=2:r=48000",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(path),
                ],
                check=True,
            )
            cls.pair.append(dict(core.probe(path), start=60 * i, length=60))

    def test_cut_roundtrip(self):
        before = deepcopy(self.pair)
        for align, left in [("center", 55), ("start", 60), ("end", 49)]:
            d = add(self.pair, align=align, ids=(1, 0))
            self.assertEqual(tx.span(d[0]), (left, left + 11))
            self.assertEqual(core.duration(d), 120)
            self.assertEqual(core.pack(d)["version"], 5)
            path = self.root / "transition.lilier"
            core.save(path, d)
            self.assertEqual(core.check(core.unpack(json.loads(path.read_text()))), d)
            changed = add(d, "doors")
            self.assertEqual(d[1][tx.IN], changed[1][tx.IN])
            self.assertEqual(add(changed, "remove"), before)
        self.assertEqual(self.pair, before)

    def test_invalid_cut(self):
        for kw in (
            {"kind": "unknown"},
            {"frames": True},
            {"frames": 2},
            {"frames": 121},
            {"align": "bad"},
            {"frames": 61, "align": "start"},
        ):
            with self.assertRaises(ValueError):
                add(self.pair, **kw)
        for kw in (
            {"track": 1},
            {"start": 61},
            {"kind": "audio"},
            {"speed": 125},
            {"phase": 1},
        ):
            with self.assertRaises(ValueError):
                add([self.pair[0], dict(self.pair[1], **kw)])
        d = add(self.pair)
        for change in (
            {"id": "missing"},
            {"frames": 4.5},
            {"kind": []},
            {"expr": "anything"},
        ):
            bad = deepcopy(d)
            bad[0][tx.OUT].update(change)
            with self.assertRaises(ValueError):
                core.check(bad)
        with self.assertRaises(ValueError):
            core.edit(d, "set", 1, start=62)
        with self.assertRaises(ValueError):
            core.edit(d, "split", frame=58)
        with self.assertRaises(ValueError):
            core.edit(d, "sequence", indices=[0], shots=[[0, 10, 30]])

    def test_link_lifetime(self):
        d = add(self.pair)
        self.assertEqual(core.edit(d, "delete", 1), [self.pair[0]])
        self.assertFalse(tx.attached(core.edit(d, "duplicate")[2]))
        self.assertFalse(tx.attached(core.edit(d, "detach", track=1)[2]))
        split = core.edit(d, "split", frame=25)
        self.assertFalse(tx.attached(split[0]))
        self.assertEqual(split[1][tx.OUT]["id"], split[2][tx.IN])
        copies = core.edit(d, "batch", indices=[0, 1], action="duplicate")
        self.assertNotEqual(copies[1][tx.IN], copies[3][tx.IN])
        self.assertEqual(len(list(tx.links(copies))), 2)
        moved = core.edit(
            d, "batch", indices=[0, 1], action="move", tracks=1, frames=13
        )
        self.assertEqual(tx.span(moved[0]), (68, 79))

    def test_images_and_motion(self):
        image = QImage(320, 180, QImage.Format_RGBA8888)
        image.fill(Qt.green)
        path = self.root / "green.png"
        self.assertTrue(image.save(str(path)))
        doc = add([self.pair[0], dict(core.probe(path), start=60, length=60)])
        d = core.edit(doc, "key", 1, frame=60, channel="scale", value=75)
        d = core.edit(d, "key", 1, frame=70, channel="scale", value=90)
        d = core.edit(d, "effect_add", 0, type_id="ffmpeg.mono")
        self.assertGreater(rgb(still(d, 60), 160, 90)[1], 140)
        self.assertLess(rgb(still(d, 65), 3, 3)[1], 12)

    def test_double_click_and_upgrade(self):
        w = self.window([])
        path = self.root / "old039.lilier"
        dest = self.root / "new039.lilier"
        core.save(path, core.edit(self.pair, "effect_add", type_id="ffmpeg.mono"))
        before = path.read_bytes()
        w.read(path)
        w.fit()
        w.selectAllClips()
        self.assertTrue(w.apply("transition", kind="doors", frames=15))
        w.multi.clear()
        w.refresh()
        point = QPoint(w.line.x(60), w.line.bounds(w.d[0]).top() + 9)
        QTest.mouseDClick(w.line, Qt.LeftButton, pos=point)
        QTest.mouseRelease(w.line, Qt.LeftButton, pos=point)
        self.assertIsNone(QApplication.activeModalWidget())
        wait(lambda: w.transitionPanel.loopTimer.isActive(), 5000)
        self.assertEqual(w.transitionPanel.kind.currentData(), "doors")
        w.transitionPanel.stop_preview()
        with patch(
            "app.QFileDialog.getSaveFileName",
            side_effect=[(str(path), ""), (str(dest), "")],
        ):
            self.assertFalse(w.write())
            self.assertTrue(w.write())
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(json.loads(dest.read_text())["version"], 5)

    def test_all_kinds(self):
        for kind in tx.KINDS:
            doc = add(self.pair, kind)
            image = still(doc, 60)
            center = rgb(image, 160, 90)
            corner = rgb(image, 12, 12)
            opposite = rgb(image, 300, 160)
            if kind == "dissolve":
                self.assertTrue(117 < center[0] < 136 and 117 < center[2] < 136, center)
            elif kind in ("dip_black", "dip_white"):
                target = 255 if kind == "dip_white" else 0
                for sample in (center, corner, opposite):
                    self.assertLess(max(abs(v - target) for v in sample), 8)
            elif kind in ("iris", "doors"):
                self.assertGreater(center[2], 235)
                self.assertGreater(corner[0], 235)
            elif kind in tx.CLASSIC:
                blue = kind in ("wipe_right", "wipe_down", "push_right", "push_down")
                self.assertGreater(corner[2 if blue else 0], 235)
                self.assertGreater(opposite[0 if blue else 2], 235)
            elif kind in (
                "zoom_in",
                "zoom_out",
                "spin",
                "shake",
                "blur",
                "glitch",
                "pixelize",
            ):
                self.assertAlmostEqual(center[0], 127, delta=8, msg=kind)
                self.assertAlmostEqual(center[2], 127, delta=8, msg=kind)
            elif kind in ("glow", "light_leak"):
                self.assertGreater(center[0], 165, kind)
            elif kind == "swish":
                self.assertGreater(corner[0], 225)
                self.assertGreater(opposite[2], 225)
            else:
                samples = [
                    rgb(image, x, y)
                    for x in range(8, 320, 16)
                    for y in range(8, 180, 16)
                ]
                self.assertGreater(max(v[0] for v in samples), 230, kind)
                self.assertGreater(max(v[2] for v in samples), 230, kind)

    def test_segment_and_audio(self):
        doc = add(self.pair)
        self.assertEqual(tx.handles(*doc), (6, 5))
        for d in (doc, self.pair):
            pcm = subprocess.check_output(
                core.command(d, "-", start=51, count=18, audition=True)
            )
            if d is doc:
                mixed = pcm
            else:
                self.assertEqual(mixed, pcm)
        pattern = self.root / "part%d.mkv"
        subprocess.run(
            core.command(doc, pattern, 180, 45, 30, preview=True, segment_frames=15),
            check=True,
            timeout=15,
        )
        pictures = []
        for j in range(2):
            pictures.extend(decode(self.root / f"part{j}.mkv", 0, 15))
        self.assertEqual(len(pictures), 30)
        for f in (54, 55, 59, 60, 61, 65, 66):
            actual = rgb(pictures[f - 45][0])
            ref = rgb(still(doc, f))
            self.assertLess(
                max(abs(x - y) for x, y in zip(actual, ref)), 8, (f, actual, ref)
            )
        out = self.root / "dissolve.mp4"
        subprocess.run(core.export_args(doc, out, 720), check=True, timeout=35)
        with av.open(str(out)) as video:
            self.assertTrue(video.streams.audio)
            count = 0
            for f, frame in enumerate(video.decode(video=0)):
                count += 1
                if f == 60:
                    plane = frame.to_rgb().planes[0]
                    r, _, b = bytes(plane)[0:3]
                    self.assertTrue(110 < r < 140 and 110 < b < 140, (r, b))
            self.assertEqual(count, 120)

    def test_actual_handles(self):
        # A single moving source split in two must remain continuous through its own dissolve.
        original = [dict(self.clip, length=120)]
        d = add(core.edit(original, "split", frame=60))
        self.assertEqual(tx.handles(*d), (0, 0))
        for frame in (56, 60, 64):
            a = still(original, frame)
            b = still(d, frame)
            errors = [
                abs(a.pixelColor(x, y).red() - b.pixelColor(x, y).red())
                for x in range(3, 320, 8)
                for y in range(2, 180, 9)
            ]
            self.assertLess(sum(errors) / len(errors), 8)

    def test_cache(self):
        doc = add(self.pair)
        versions = versions_for(doc)

        def key(d, at):
            return key_for(d, at, 5, 180, versions)

        self.assertEqual(key(doc, 0), key(self.pair, 0))
        self.assertEqual(key(doc, 90), key(self.pair, 90))
        self.assertNotEqual(key(doc, 55), key(self.pair, 55))
        self.assertEqual(key(doc, 55), key(add(self.pair), 55))
        self.assertNotEqual(
            key(doc, 55), key(core.edit(doc, "set", 1, brightness=5), 55)
        )
        self.assertNotEqual(
            key(doc, 60), key(core.edit(doc, "set", 0, brightness=5), 60)
        )

    def test_inside_reads_only_selected_frames(self):
        original = core.edit([dict(self.clip, length=120, src=10)], "split", frame=60)
        d = core.edit(
            original,
            "transition",
            indices=[0, 1],
            kind="dissolve",
            frames=11,
            inside=True,
        )
        self.assertEqual(tx.handles(*d), (6, 5))
        views = list(tx.render_layers(d, [], 55, 11, core.advance))
        self.assertEqual(
            [(c["src"], info[1], info[2]) for c, _, _, info in views],
            [(65, 5, 0), (70, 6, 5)],
        )
        versions = versions_for(d)
        self.assertNotEqual(
            key_for(d, 55, 10, 180, versions),
            key_for(add(original), 55, 10, 180, versions),
        )
        out = self.root / "inside.mkv"
        subprocess.run(
            core.command(d, out, 180, 55, 11, preview=True), check=True, timeout=10
        )
        frames = list(decode(out, 0, 11))
        self.assertEqual(len(frames), 11)
        for i in (1, 5, 9):
            im = still(d, 55 + i)
            self.assertLess(
                max(abs(a - b) for a, b in zip(rgb(im), rgb(frames[i][0]))), 12
            )

    def test_sizes(self):
        w = self.window(self.pair)
        w.seek(60)
        w.selectAllClips()
        for width, height in [(1366, 768), (1920, 1080), (2560, 1440)]:
            w.setFixedSize(width, height)
            panel = open_transition(w)
            self.assertTrue(panel.active)
            panel.inside.setChecked(True)
            panel.frames.setValue(15)
            panel.inside.click()
            panel.frames.setFocus()
            QTest.keyClick(panel.frames, Qt.Key_Up)
            self.assertEqual(panel.frames.value(), 16)
            wait(lambda panel=panel: w.view.transitionImage is not None, 5000)
            self.assertTrue(panel.rect().contains(panel.applyBtn.geometry()))
            QTest.mouseMove(panel.applyBtn)
            QTest.qWait(70)
            capture(w, f"039-hover-{width}-{w.devicePixelRatio()}")
            QTest.mousePress(panel.applyBtn, Qt.LeftButton)
            capture(w, f"039-press-{width}-{w.devicePixelRatio()}")
            QTest.mouseRelease(panel.applyBtn, Qt.LeftButton, pos=QPoint(-5, -5))
            panel.stop_preview()
            QTest.qWait(50)
        self.assertFalse(w.undo)

    def test_chains_and_alpha(self):
        doc = add(self.pair) + [dict(self.pair[0], start=120)]
        with self.assertRaises(ValueError):
            add(doc, frames=60, align="end", ids=(1, 2))
        doc = add(doc, ids=(1, 2))
        doc = core.edit(doc, "set", opacity=0)
        doc.append(dict(self.pair[0], track=1, start=56, length=5))
        self.assertGreater(rgb(still(doc, 60))[0], 240)
        doc.pop()
        self.assertLess(rgb(still(doc, 60))[0], 10)
        out = self.root / "chains.mkv"
        subprocess.run(
            core.command(doc, out, 180, 58, 66, preview=True), check=True, timeout=15
        )
        frames = list(decode(out, 0, 66))
        self.assertEqual(len(frames), 66)
        self.assertGreater(rgb(frames[62][0])[0], 110)

    def test_ai_plan(self):
        step = {
            "op": "transition",
            "clip": 1,
            "next": 2,
            "kind": "iris",
            "frames": 15,
            "align": "center",
        }
        result = ai_edit.propose(self.pair, (0, 1), {"steps": [step]})
        self.assertEqual(result.document[0][tx.OUT]["kind"], "iris")
        self.assertIn("重复", result.lines[0])
        for kw in [{"next": 1}, {"frames": True}, {"kind": "remove"}, {"next": 3}]:
            with self.assertRaises(ValueError):
                ai_edit.propose(self.pair, (0, 1), {"steps": [dict(step, **kw)]})

    def test_native(self):
        w = self.window(self.pair)
        w.seek(60)
        w.line.setFocus()
        self.assertIsNone(open_transition(w))
        w.selectAllClips()
        w.line.lockTrack(0)
        self.assertIsNone(open_transition(w))
        w.line.lockTrack(0)
        QTest.keyClick(w.line, Qt.Key_X, Qt.ControlModifier | Qt.AltModifier)
        panel = w.transitionPanel
        wait(lambda: panel.active, 2000)
        self.assertIsNone(QApplication.activeModalWidget())
        panel.frames.setValue(17)
        panel.kind.setCurrentIndex(1)
        wait(lambda: w.view.transitionImage is not None, 5000)
        self.assertIn("重复", panel.status.text())
        capture(w, f"039-preview-{w.devicePixelRatio()}")
        QTest.keyClick(panel, Qt.Key_Escape)
        self.assertFalse(w.undo)
        self.assertEqual(w.f, 60)
        panel = open_transition(w)
        panel.align.setCurrentIndex(1)
        panel.frames.setValue(80)
        self.assertFalse(panel.applyBtn.isEnabled())
        panel.frames.setValue(15)
        QTest.mouseClick(panel.applyBtn, Qt.LeftButton)
        self.assertEqual(w.selection(), {0, 1})
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.f, 60)
        QTest.qWait(200)
        capture(w, f"039-workspace-{w.devicePixelRatio()}")
        seen = []

        def menu():
            popup = QApplication.activePopupWidget()
            if popup:
                seen.extend(popup.actions())
                capture(popup, f"039-menu-{w.devicePixelRatio()}")
                popup.close()

        QTimer.singleShot(120, menu)
        QTest.mouseClick(w.line, Qt.RightButton, pos=w.line.bounds(w.d[0]).center())
        self.assertIn(w.transitionAction, seen)
        panel = open_transition(w)
        panel.remove.click()
        self.assertEqual(w.d, self.pair)
        w.history(w.undo, w.redo)
        self.assertIn(tx.OUT, w.d[0])
        w.history(w.redo, w.undo)
        self.assertEqual(w.d, self.pair)

    def test_dialogue_audition(self):
        d = core.edit(self.pair, "transition", indices=[0, 1], kind="iris")
        self.assertTrue(d[0][tx.OUT]["inside"])
        w = self.window(d)
        dlg = open_dialogue(w)
        dlg.populate(
            [dialogue.Cue(0, 8, "第一句"), dialogue.Cue(10, 18, "第二句")], "测试"
        )
        dlg.listen()
        self.assertTrue(dlg.audio.active)
        dlg.audio.stop()
        dlg.set_omitted({0})
        dlg.listen_cut()
        self.assertTrue(dlg.audio.active)
        dlg.audio.stop()
        dlg.applyBtn.click()
        self.assertIn("移除", dlg.status.text())
        self.assertFalse(w.undo)
        self.assertEqual(w.d, d)
        dlg.reject()

    def test_inventory(self):
        root = self.root / "候选"
        root.mkdir()
        (root / "example.prm").write_bytes(header())
        (root / "other.aex").write_bytes(header(marker=False))
        (root / "corrupt.ofx").write_bytes(b"bad")
        (root / "package.ccx").write_bytes(b"not unpacked")
        (root / "build").mkdir()
        (root / "build" / "skip.dll").write_bytes(header())
        report = plugin_probe.inventory([str(root), str(root)])
        self.assertEqual(len(report["items"]), 4)
        rows = {row["family"]: row for row in report["items"]}
        self.assertTrue(rows["Premiere 候选"]["pipl"])
        self.assertFalse(rows["AE 候选"]["pipl"])
        self.assertEqual(
            rows["Premiere 候选"]["hash"], hashlib.sha256(header()).hexdigest()
        )
        self.assertIn("异常", rows["OpenFX 候选"]["status"])
        self.assertIn("未解包", rows["UXP 安装包"]["status"])

    def test_probe_bad_resources(self):
        data = header()
        struct.pack_into("<I", data, 528, 0xFFFFFFFF)
        path = self.root / "bad.prm"
        path.write_bytes(data)
        self.assertIn("异常", plugin_probe.candidate(path)["status"])
        path.write_bytes(header(machine=0xAA64))
        self.assertIn("非 x64", plugin_probe.candidate(path)["status"])
        ignored = self.root / "dist"
        ignored.mkdir()
        self.assertTrue(plugin_probe.inventory([str(ignored)])["warnings"])
        with patch("plugin_probe.MAX_ENTRIES", 0):
            self.assertTrue(plugin_probe.inventory([str(self.root)])["limited"])

    def test_worker(self):
        w = self.window([])
        root = self.root / "插件检查"
        root.mkdir()
        sample = root / "synthetic.prm"
        sample.write_bytes(header())
        (root / "duplicate.aex").write_bytes(header())
        dlg = PluginCheck(w)
        dlg.open()
        with patch(
            "plugin_ui.QFileDialog.getExistingDirectory", return_value=str(root)
        ):
            dlg.add.click()
            dlg.add.click()
        self.assertEqual(dlg.paths.count(), 1)
        dlg.run.click()
        wait(lambda: dlg.process is None, 4000)
        self.assertEqual(dlg.table.topLevelItemCount(), 2, dlg.status.text())
        self.assertIn("重复", dlg.table.topLevelItem(1).text(4))
        dlg.table.setCurrentItem(dlg.table.topLevelItem(0))
        self.assertIn(hashlib.sha256(header()).hexdigest(), dlg.info.text())
        dlg.auto.click()
        QTest.qWait(100)
        capture(dlg, f"039-probe-{w.devicePixelRatio()}")
        dlg.reject()
        dlg = PluginCheck(w)
        dlg.open()
        wait(lambda: dlg.table.topLevelItemCount() == 2, 4000)
        dlg.run.click()
        dlg.stop.click()
        self.assertIsNone(dlg.process)
        self.assertEqual(dlg.table.topLevelItemCount(), 2)
        dlg.paths.setCurrentRow(0)
        dlg.remove.click()
        self.assertTrue(sample.exists())
        self.assertEqual(dlg.paths.count(), 0)
        dlg.reject()


if __name__ == "__main__":
    unittest.main()

"""Synthetic render, project and native editor regression for layered sequences."""

import json
import os
import subprocess
import unittest
from copy import deepcopy

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QLineEdit

import core
from bench_seek import wait
from core import edit
from preview import key_for, versions_for
from test_effect_keys import pixels
from test_v031 import EditorFixture
from test_workspace import capture


def layer(doc, kind="adjustment", track=1, start=2, length=8, **kw):
    return edit(doc, "layer", track=track, start=start, length=length, kind=kind, **kw)


def sample(frame, x=240, y=135):
    at = (480 * y + x) * 3
    return tuple(frame[at : at + 3])


def pcm(doc, start=0, count=12):
    return subprocess.check_output(
        core.command(doc, "-", 270, start, count, audition=True)
    )


class Layers(EditorFixture, unittest.TestCase):
    def video(self):
        return [dict(self.clip, length=30, src=12)]

    def still(self, name, color):
        img = QImage(160, 90, QImage.Format_RGBA8888)
        img.fill(QColor(color))
        path = self.root / name
        self.assertTrue(img.save(str(path)))
        return str(path)

    def roundtrip(self, d):
        path = self.root / "嵌套.lilier"
        core.save(path, d)
        self.assertEqual(core.format_version(d), 11)
        self.assertEqual(core.check(core.unpack(json.loads(path.read_text()))), d)

    def test_nested_roundtrip_and_restore(self):
        d = self.video() + [dict(self.clip, start=40, length=12, track=1)]
        d = edit(d, "batch", action="group", indices=[0, 1])
        d = edit(d, "mark", side="in", frame=3)
        before = deepcopy(d)
        x = edit(d, "nest", indices=[1, 0])
        self.assertEqual(d, before)
        self.assertEqual(x[0]["length"], 52)
        self.assertEqual(edit(x, "expand"), d)
        y = edit(x, "nest", indices=[0])
        self.roundtrip(y)
        self.assertEqual(edit(y, "expand"), x)
        y = edit(y, "set", track=1, start=9)
        self.assertEqual(edit(y, "expand")[0]["start"], 9)
        self.assertEqual(edit(y, "expand")[0]["track"], 1)
        self.assertEqual(core.format_version(d), 8)

    def test_atomic_rejections(self):
        d = self.video() + [
            dict(self.clip, start=40, length=12),
            dict(self.clip, start=34, length=4),
        ]
        for ids in ([], [True], [0, 0], [0, 1], [3]):
            with self.assertRaises(ValueError):
                edit(d, "nest", indices=ids)
        x = edit(d, "nest", indices=[0])
        clipped = edit(x, "trim", 2, left=4)
        with self.assertRaises(ValueError):
            edit(clipped, "expand", 2)
        with self.assertRaises(ValueError):
            edit(x, "replace_children", 2, children=[self.clip])
        with self.assertRaises(ValueError):
            edit(x, "replace_children", 2, children=[])
        with self.assertRaises(ValueError):
            edit(x, "speed", 2, value=200)
        for _ in range(7):
            x = edit(x, "nest", indices=[2])
        with self.assertRaises(ValueError):
            edit(x, "nest", indices=[2])

    def test_adjustment_range_and_order(self):
        d = self.video()
        x = edit(layer(d), "set", 1, fx=["反色"])
        base = pixels(d, 0, 12, self.root)
        actual = pixels(x, 0, 12, self.root)
        self.assertEqual(base[:2] + base[10:], actual[:2] + actual[10:])
        self.assertNotEqual(actual[2], base[2])
        self.assertEqual(pixels(x, 5, 6, self.root), actual[5:11])
        self.assertEqual(pcm(x), pcm(d))
        y = layer(x, "shape", track=2, width=40, height=40, color="#FF0000")
        r, g, b = sample(pixels(y, 5, 1, self.root)[0])
        self.assertTrue(r > 220 and g < 25 and b < 25, (r, g, b))
        self.assertEqual(pixels(layer(d), 0, 12, self.root), base)
        self.roundtrip(y)

    def test_adjustment_keyframes(self):
        x = layer(self.video(), start=4, length=12)
        x = edit(x, "key", 1, channel="brightness", frame=4, value=-50)
        x = edit(x, "key", 1, channel="brightness", frame=15, value=50)
        actual = pixels(x, 0, 18, self.root)
        self.assertEqual(actual[9:15], pixels(x, 9, 6, self.root))
        x = edit(x, "effect_add", 1, type_id="ffmpeg.negate")
        x = edit(x, "set", 1, opacity=0)
        self.assertEqual(
            pixels(x, 4, 1, self.root), pixels(self.video(), 4, 1, self.root)
        )

    def test_recursive_composition_transparency_and_cache(self):
        d = self.video()
        text = layer(d, "shape", track=1, color="#FF0000", shape="ellipse")
        x = edit(text, "nest", indices=[1])
        x = edit(x, "nest", indices=[1])
        base = pixels(d, 3, 1, self.root)[0]
        actual = pixels(x, 3, 1, self.root)[0]
        self.assertEqual(sample(base, 16, 16), sample(actual, 16, 16))
        self.assertGreater(sample(actual)[0], 220)
        self.assertLess(sample(actual)[1], 25)
        self.assertEqual(versions_for(x), versions_for(d))
        self.assertEqual(pixels(x, 2, 7, self.root)[2], pixels(x, 4, 1, self.root)[0])
        self.assertEqual(pcm(x), pcm(d))
        y = edit(x, "set", 1, x=400)
        self.assertNotEqual(
            key_for(x, 0, 12, 270, versions_for(x)),
            key_for(y, 0, 12, 270, versions_for(y)),
        )
        self.roundtrip(y)

    def test_nested_relink_and_protection(self):
        import layers

        d = self.video()
        x = edit(d, "nest", indices=[0])
        y = edit(d + x, "set", 1, track=1)
        path = self.still("替代.png", "#99BB44")
        z = edit(y, "relink", path=path)
        self.assertEqual([c["path"] for c in layers.media(z)], [path, path])
        self.assertFalse(z[1]["audio"])
        self.roundtrip(z)
        with self.assertRaises(ValueError):
            edit(layer(d), "nest", indices=[1])

    def test_nested_audio_split_export(self):
        d = self.video()
        x = edit(d, "nest", indices=[0])
        x = edit(x, "nest", indices=[0])
        self.assertEqual(pcm(x), pcm(d))
        y = edit(x, "split", frame=6)
        self.assertEqual(pixels(x, 0, 13, self.root), pixels(y, 0, 13, self.root))
        self.assertEqual(pcm(x, 8), pcm(y, 8))
        out = self.root / "nested.mp4"
        subprocess.run(
            core.export_args(y, out, 720, start=2, count=14, resolution=(480, 270)),
            check=True,
        )
        meta = core.probe(out)
        self.assertTrue(meta["audio"])
        self.assertEqual(meta["length"], 14)
        self.roundtrip(y)

    def test_audio_mix_cache_and_remap(self):
        d = self.video() + [dict(self.clip, src=50, track=1, length=30)]
        x = edit(d, "track_audio", track=0, mode="mute")
        y = edit(d, "track_audio", track=1, mode="solo")
        self.assertEqual(pcm(x), pcm(y))
        self.assertEqual(pcm(y), pcm([d[1]]))
        self.assertNotEqual(pcm(d), pcm(y))
        self.assertNotEqual(
            key_for(d, 0, 12, 270, versions_for(d)),
            key_for(x, 0, 12, 270, versions_for(x)),
        )
        self.roundtrip(x)
        both = edit(x, "track_audio", track=0, mode="solo")
        self.assertEqual(both.mute, [])
        self.assertEqual(both.solo, [0])
        self.assertEqual(pcm(both), pcm(self.video()))
        moved = edit(both, "add_track", track=0)
        self.assertEqual(moved.solo, [1])
        self.assertEqual(edit(moved, "remove_track", track=0), both)
        with self.assertRaises(ValueError):
            pcm(edit(self.video(), "track_audio", track=0, mode="mute"))

    def test_title_and_validation(self):
        d = layer([], "title", 0, 0, 30, text="日本語 剪辑 100%:';[]")
        frame = pixels(d, 0, 1, self.root)[0]
        self.assertGreater(max(frame), 220)
        y = edit(d, "layer_style", text="字幕", size=130, color="#00FF00")
        self.assertNotEqual(pixels(y, 0, 1, self.root)[0], frame)
        for args in (
            dict(text=""),
            dict(text="a\nb"),
            dict(color="red;null"),
            dict(size=True),
        ):
            with self.assertRaises(ValueError):
                edit(y, "layer_style", **args)
        self.roundtrip(y)

    def test_png_sequence_order_and_hold(self):
        paths = [
            self.still(f"帧{n}.png", color)
            for n, color in [(10, "blue"), (2, "red"), (3, "green")]
        ]
        for hold in [1, 2, 3]:
            d = edit([], "png_sequence", paths=paths, hold=hold)
            self.assertEqual(core.duration(d), hold * 3)
            actual = pixels(d, 0, hold * 3, self.root)
            self.assertEqual(actual[:hold], [actual[0]] * hold)
            self.assertGreater(sample(actual[0])[0], 220)
            self.assertGreater(sample(actual[-1])[2], 220)
            self.assertEqual(len(edit(d, "expand")), 3)
            self.roundtrip(d)
        with self.assertRaises(ValueError):
            edit([], "png_sequence", paths=[self.clip["path"]])

    def editor(self, doc):
        w = self.window(doc)
        w.setFixedSize(*map(int, os.getenv("LAYER_SIZE", "1366x768").split("x")))
        w.fit()
        w.activateWindow()
        w.line.setFocus()
        wait(lambda: w.line.hasFocus() and w.isActiveWindow())
        return w

    def shot(self, w, name, obj=None):
        QTest.qWait(180)
        capture(obj or w, f"layers-{w.width()}-{w.devicePixelRatio()}-{name}")

    def test_anchor_render_and_restore(self):
        d = layer([], "shape", 0, 0, 20, width=10, height=10, color="#FF0000")
        d = edit(d, "anchor", x=200, y=0)
        rotated = edit(d, "set", angle=180)
        self.roundtrip(rotated)
        img = pixels(rotated, 0, 1, self.root)[0]
        self.assertGreater(sample(img, 340)[0], 220)
        self.assertLess(sample(img, 240)[0], 25)
        scaled = edit(d, "set", scale=50)
        img = pixels(scaled, 0, 1, self.root)[0]
        self.assertGreater(sample(img, 265)[0], 220)
        self.assertLess(sample(img, 240)[0], 25)
        scaled = edit(scaled, "key", channel="angle", frame=0, value=0)
        scaled = edit(scaled, "key", channel="angle", frame=15, value=120)
        self.assertEqual(
            pixels(scaled, 5, 1, self.root), pixels(scaled, 0, 8, self.root)[5:6]
        )
        for x in [-4001, False, "2"]:
            with self.assertRaises(ValueError):
                edit(d, "anchor", x=x, y=0)
        sound = edit(edit(self.video(), "anchor", x=100, y=0), "detach", track=1)
        self.assertNotIn("pivot", sound[1])

    def test_import_alpha_and_gif(self):
        for name, codec in (
            ("alpha.mov", ["-c:v", "qtrle", "-pix_fmt", "argb"]),
            ("loop.gif", []),
        ):
            path = self.root / name
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=red@0.5:s=160x90:r=30:d=1,format=rgba",
                    *codec,
                    str(path),
                ],
                check=True,
            )
            d = edit([], "add", path=str(path))
            self.assertEqual(d[0]["kind"], "video")
            self.assertTrue(28 <= core.duration(d) <= 32)
            r, g, b = sample(pixels(d, 7, 1, self.root)[0])
            self.assertTrue(g < 20 and b < 20, (r, g, b))
            if name.endswith(".mov"):
                self.assertTrue(110 < r < 145, (r, g, b))
            else:
                self.assertGreater(r, 220)

    def test_native_guides(self):
        from monitor_handles import geometry

        d = layer([], "shape", 0, 0, 30)
        w = self.editor(d)
        wait(lambda: w.view.img is not None)
        QTest.mouseClick(w.guides, Qt.LeftButton)
        w.pivot[0].setValue(100)
        self.assertEqual(w.d[0]["pivot"], [100, 0])
        v = w.view
        pivot, corners, spin = geometry(v, w.d[0], {})
        self.shot(w, "handles")
        self.assertGreater((spin - pivot).manhattanLength(), 24)
        start = corners[0].toPoint()
        end = ((corners[0] + pivot) / 2).toPoint()
        QTest.mousePress(v, Qt.LeftButton, pos=start)
        self.assertEqual(v.handle, "scale")
        QTest.mouseMove(v, end)
        self.shot(w, "transform")
        QTest.keyClick(v, Qt.Key_Escape)
        QTest.mouseRelease(v, Qt.LeftButton, pos=end)
        self.assertEqual(w.d[0]["scale"], 100)
        QTest.mousePress(v, Qt.LeftButton, pos=start)
        QTest.mouseMove(v, end)
        QTest.mouseRelease(v, Qt.LeftButton, pos=end)
        self.assertAlmostEqual(w.d[0]["scale"], 50, delta=2)
        self.assertEqual(len(w.undo), 2)
        w.history(w.undo, w.redo)
        QTest.mousePress(v, Qt.LeftButton, pos=spin.toPoint())
        self.assertEqual(v.handle, "angle")
        QTest.mouseMove(v, spin.toPoint() + QPoint(48, 0))
        QTest.mouseRelease(v, Qt.LeftButton, pos=spin.toPoint() + QPoint(48, 0))
        self.assertNotEqual(w.d[0]["angle"], 0)
        w.resetBtn.click()
        self.assertNotIn("pivot", w.d[0])
        w.line.lockTrack(0)
        self.assertFalse(w.guides.isEnabled())

    def test_mask_key_and_inversion(self):
        d = layer([], "shape", 0, 0, 30, color="#00FF00", width=100, height=100)
        m = dict(
            type="ellipse", x=50, y=50, width=50, height=50, invert=False, feather=0
        )
        for shape in ("rect", "ellipse"):
            x = edit(d, "matte", value=dict(m, type=shape))
            frame = pixels(x, 0, 1, self.root)[0]
            self.assertGreater(sample(frame)[1], 225)
            self.assertLess(sample(frame, 5)[1], 15)
            y = edit(x, "matte", value=dict(m, type=shape, invert=True, feather=30))
            frame = pixels(y, 0, 1, self.root)[0]
            self.assertLess(sample(frame)[1], 15)
            self.assertGreater(sample(frame, 5)[1], 225)
            self.assertTrue(60 < sample(frame, 342)[1] < 200)
            self.assertEqual(edit(x, "matte", value=None), d)
            self.roundtrip(x)
        z = edit(
            d, "matte", value=dict(type="key", color="#00FF00", similarity=10, blend=5)
        )
        self.assertLess(max(pixels(z, 0, 1, self.root)[0]), 10)
        with self.assertRaises(ValueError):
            edit(z, "matte", value=dict(z[0]["matte"], color="bad;movie"))

    def test_native_mask_and_cancel(self):
        from PySide6.QtWidgets import QComboBox

        w = self.editor(self.video())
        seen = []

        def visit(accept):
            dlg = QApplication.activeModalWidget()
            try:
                ok = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                mode = dlg.findChild(QComboBox)
                wait(ok.isEnabled, 4000)
                self.shot(w, "matte", dlg)
                mode.setCurrentIndex(2)
                wait(ok.isEnabled, 4000)
                self.shot(w, "key", dlg)
                field = next(
                    f
                    for f in dlg.findChildren(QLineEdit)
                    if "HEX" in f.accessibleName()
                )
                field.setText("invalid")
                QTest.qWait(200)
                seen.append(ok.isEnabled())
                field.setText("#00FF00")
                wait(ok.isEnabled, 4000)
                if accept:
                    QTest.mouseClick(ok, Qt.LeftButton)
                else:
                    QTest.keyClick(dlg, Qt.Key_Escape)
            finally:
                if dlg and dlg.isVisible():
                    dlg.reject()

        for accept in (False, True):
            QTimer.singleShot(150, lambda: visit(accept))
            w.matteAction.trigger()
            self.assertEqual(len(w.undo), int(accept))
            self.assertNotIn("matte", w.jobs)
        self.assertEqual(seen, [False, False])
        self.assertEqual(w.d[0]["matte"]["color"], "#00FF00")

    def test_preset_relative_keys_and_no_paths(self):
        import effects
        import presets

        d = edit(self.video(), "effect_add", type_id="ffmpeg.negate")
        channel = next(iter(effects.bindings(d[0])))
        for frame, value in [(0, 80), (12, 20)]:
            d = edit(d, "key", channel=channel, frame=frame, value=value)
        path = presets.store(self.root / "动画", d[0])
        self.assertNotIn("path", path.read_text())
        loaded = presets.load(path)
        self.assertEqual(loaded["keys"][channel], [[0, 80], [12, 20]])
        result = edit(
            d,
            "batch",
            indices=[0],
            source=loaded,
            channels=["fx"],
            action="attributes",
            effect_mode="append",
        )
        self.assertEqual(len(result[0]["fx"]), 2)
        self.assertEqual(len(result[0]["keys"]), 2)
        with self.assertRaises(FileExistsError):
            presets.store(path, d[0])
        with self.assertRaises(ValueError):
            presets.unpack(dict(presets.pack(d[0]), path="bad"))
        self.assertEqual(
            presets.unpack(presets.pack(dict(self.clip, fx=["黑白"])))["fx"][0]["type"],
            "ffmpeg.mono",
        )

    def test_native_timeline(self):
        w = self.editor(self.video())
        w.seek(7)
        wait(lambda: w.view.img is not None)
        self.shot(w, "before")
        line = w.line
        pos = QPoint(45, line.bounds(w.d[0]).center().y())
        QTest.mouseMove(line, pos)
        self.shot(w, "hover", line)
        QTest.mouseClick(line, Qt.LeftButton, pos=pos)
        self.assertEqual(w.d.mute, [0])
        QTest.mouseClick(line, Qt.LeftButton, pos=pos + QPoint(24, 0))
        self.assertEqual(w.d.solo, [0])
        QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w.d.mute, [0])
        w.mixes["mute"].trigger()
        QTest.keyClick(line, Qt.Key_Y, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(w.d[1]["kind"], "adjustment")
        self.assertTrue(w.apply("effect_add", type_id="ffmpeg.negate"))
        QTest.qWait(480)
        self.shot(w, "adjust")
        w.selectAllClips()
        line.lockTrack(1)
        self.assertFalse(w.nestLayer.isEnabled())
        line.lockTrack(1)
        line.setFocus()
        QTest.keyClick(line, Qt.Key_N, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(len(w.d), 1)
        self.assertEqual(w.d[0]["kind"], "compound")
        self.assertEqual(len(w.assets), 1)
        self.shot(w, "nested")
        w.expandLayer.trigger()
        self.assertEqual(len(w.d), 2)
        self.assertEqual(w.selection(), {0, 1})
        w.history(w.undo, w.redo)
        self.assertEqual(w.d[0]["kind"], "compound")
        w.history(w.redo, w.undo)
        self.assertEqual(len(w.d), 2)

    def test_native_edit_child_cancel_and_apply(self):
        w = self.editor(edit(self.video(), "nest", indices=[0]))
        seen = []

        def visit(accept):
            dlg = QApplication.activeModalWidget()
            try:
                child = dlg.findChild(type(w))
                seen.append(child.apply("set", x=150))
                child.fit()
                self.shot(w, "child", dlg)
                if accept:
                    QTest.mouseClick(
                        dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok),
                        Qt.LeftButton,
                    )
                else:
                    QTest.keyClick(dlg, Qt.Key_Escape)
            finally:
                if dlg and dlg.isVisible():
                    dlg.reject()

        for accept in (False, True):
            QTimer.singleShot(360, lambda: visit(accept))
            w.editLayer.trigger()
            self.assertEqual(len(w.undo), int(accept))
        self.assertEqual(seen, [True, True])
        self.assertEqual(w.d[0]["children"][0]["x"], 150)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d[0]["children"][0]["x"], 0)

    def test_native_title_and_menu(self):
        w = self.editor([])
        self.assertFalse(w.nestLayer.isEnabled())
        self.shot(w, "empty")
        w.titleLayer.trigger()
        panel = w.titlePanel
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertTrue(panel.dock.isVisible())
        ok = panel.pages["style"].applyBtn
        self.assertFalse(ok.isEnabled())
        panel.text.setText("利莉尔 · こんにちは")
        self.assertTrue(ok.isEnabled())
        self.shot(w, "title", panel.dock)
        QTest.mousePress(ok, Qt.LeftButton)
        self.shot(w, "pressed", panel.dock)
        QTest.mouseRelease(ok, Qt.LeftButton)
        self.assertEqual(w.d[0]["kind"], "title")
        self.assertFalse(w.assets)
        w.fit()
        wait(lambda: w.view.img is not None)
        self.shot(w, "title-full")
        w.layerMenu.popup(w.mapToGlobal(QPoint(240, 40)))
        self.shot(w, "menu", w.layerMenu)
        w.layerMenu.close()


if __name__ == "__main__":
    unittest.main()

"""Effect animation across native controls, edits, preview windows and export."""

import json
import subprocess
import unittest
from copy import deepcopy

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

import core
import effects
from preview import key_for, versions_for
from test_v031 import EditorFixture


def add_animation(doc, spec, points, mode="linear"):
    doc = core.edit(doc, "effect_add", type_id=spec.id)
    key = effects.channel(doc[0]["fx"][-1], spec.parameters[0])
    for frame, value in points:
        doc = core.edit(doc, "key", channel=key, frame=frame, value=value)
    if mode != "linear":
        doc = core.edit(doc, "curve", channel=key, mode=mode)
    return doc, key


def pixels(doc, start, count, folder):
    args = core.command(doc, "-", 270, start, count, loop_frames=True)
    raw = subprocess.check_output(core.graph_args(args, folder / "fx.ffgraph"))
    stride = 480 * 270 * 3
    assert len(raw) == stride * count
    return [raw[i : i + stride] for i in range(0, len(raw), stride)]


class EffectKeys(EditorFixture, unittest.TestCase):
    def test_steps(self):
        for mode in ("linear", "smooth", "hold", [100, 0, 40, 90]):
            doc, k = add_animation(
                [self.clip], effects.FX["柔焦"], [(4, 1), (35, 18), (37, 3), (80, 15)]
            )
            for at in [4, 35, 37]:
                doc = core.edit(doc, "interval", channel=k, frame=at, mode=mode)
            for start, n in [(0, 100), (26, 52), (35, 1), (37, 1), (39, 42), (91, 4)]:
                events = dict(core.effect_steps(doc[0], k, start, n))
                value = events[0]
                for i in range(n):
                    value = events.get(i, value)
                    self.assertEqual(
                        value, core.value_at(doc[0], start + i, k), (mode, start, i)
                    )
        for bad in (0, 21, 2.5, True):
            with self.assertRaises(ValueError):
                core.edit(doc, "key", channel=k, frame=20, value=bad)
        with self.assertRaises(ValueError):
            core.edit(doc, "key", channel=k + "x", frame=24, value=5)

    def test_roundtrip_and_removal(self):
        d, first = add_animation([self.clip], effects.FX["柔焦"], [(8, 3), (40, 15)])
        d, second = add_animation(d, effects.FX["柔焦"], [(8, 11), (40, 7)], "smooth")
        d = core.edit(d, "interval", channel=first, frame=8, mode=[10, 80, 30, 60])
        path = self.root / "keys.lilier"
        core.save(path, d)
        raw = json.loads(path.read_text())
        self.assertEqual(raw["version"], 10)
        self.assertEqual(core.check(core.unpack(raw)), d)
        uid = d[0]["fx"][0]["id"]
        moved = core.edit(d, "effect_move", instance=uid, index=1)
        self.assertEqual(core.value_at(moved[0], 8, first), 3)
        self.assertEqual(core.value_at(moved[0], 8, second), 11)
        off = core.edit(moved, "effect_enable", instance=uid, enabled=False)
        self.assertNotIn(first, core.channels(off[0]))
        self.assertEqual(
            core.edit(off, "effect_enable", instance=uid, enabled=True), moved
        )
        dropped = core.edit(off, "effect_remove", instance=uid)
        self.assertNotIn(first, dropped[0]["keys"])
        self.assertNotIn(first, dropped[0]["intervals"])
        self.assertIn(second, dropped[0]["keys"])
        versions = versions_for(d)
        self.assertEqual(
            key_for(off, 0, 50, 270, versions), key_for(dropped, 0, 50, 270, versions)
        )
        canonical = effects.render_view(moved[0])
        core.check([canonical])
        for k1, k2 in zip(effects.bindings(moved[0]), effects.bindings(canonical)):
            self.assertEqual(
                core.value_at(moved[0], 17, k1), core.value_at(canonical, 17, k2)
            )
        self.assertNotEqual(
            key_for(d, 0, 50, 270, versions), key_for(moved, 0, 50, 270, versions)
        )
        removed = core.edit(dropped, "clear_keys", channel=second, frame=40)
        self.assertEqual(removed[0]["fx"][0]["params"], {"sigma": 7})
        self.assertEqual(core.format_version(removed), 4)
        self.assertFalse(core.edit(d, "clear_motion", fx=[])[0]["fx"])

    def test_clip_edits(self):
        d, k = add_animation([self.clip], effects.FX["反色"], [(4, 10), (40, 82)])
        child = core.edit(d, "split", frame=20)
        self.assertEqual(core.value_at(child[1], 23, k), 48)
        trimmed = core.edit(d, "trim", left=12, right=45)
        self.assertEqual(core.value_at(trimmed[0], 23, k), 48)
        copied = core.edit(
            d + [dict(self.clip, track=1, src=5, length=100)],
            "batch",
            action="attributes",
            indices=[1],
            source=0,
            channels=["fx"],
        )
        self.assertEqual(core.value_at(copied[1], 23, k), 48)
        self.assertEqual(core.keyframes(copied[1], k), [4, 40])
        frozen = core.edit(d, "freeze", frame=23, length=4)
        self.assertTrue(frozen[1]["hold"])
        self.assertEqual(core.value_at(frozen[1], 24, k), 48)
        shifted = core.edit(d, "key_bundle", action="move", frames=[4, 40], delta=2)
        self.assertEqual(core.keyframes(shifted[0]), [6, 42])
        self.assertEqual(core.value_at(shifted[0], 25, k), 48)
        detached = core.edit(d, "detach", track=1)
        self.assertFalse(core.keyframes(detached[1]))

    def test_each_render_and_seek(self):
        for spec in effects.BUILTINS:
            with self.subTest(effect=spec.name):
                p = spec.parameters[0]
                low, high = (2, 15) if p.key == "sigma" else (10, 84)
                d, k = add_animation(
                    [dict(self.clip, length=14)], spec, [(1, low), (7, high), (11, low)]
                )
                full = pixels(d, 0, 14, self.root)
                section = pixels(d, 4, 8, self.root)
                for i, actual in enumerate(section, 4):
                    self.assertTrue(actual == full[i], (spec.name, "seek", i))
                for i in (1, 5, 7, 10, 11):
                    ref = core.edit(d, "clear_keys", channel=k, frame=i)
                    static = pixels(ref, i, 1, self.root)[0]
                    self.assertTrue(
                        full[i] == static,
                        (spec.name, "value", i, core.value_at(d[0], i, k)),
                    )
                split = core.edit(d, "split", frame=6)
                self.assertTrue(pixels(split, 0, 14, self.root) == full)

    def test_mixed_export(self):
        doc = [dict(self.clip, length=18)]
        for name, values in [
            ("反色", (15, 80)),
            ("柔焦", (2, 11)),
            ("增亮", (0, 21)),
            ("黑白", (80, 8)),
            ("柔焦", (8, 1)),
        ]:
            doc, _ = add_animation(
                doc, effects.FX[name], [(2, values[0]), (14, values[1])]
            )
        ref = pixels(doc, 3, 12, self.root)
        out = self.root / "effect-keys.mp4"
        args = core.export_args(doc, out, 720, start=3, count=12, resolution=(480, 270))
        subprocess.run(core.graph_args(args, self.root / "export.ffgraph"), check=True)
        cache = self.root / "keys.mkv"
        canonical = [effects.render_view(doc[0])]
        args = core.command(canonical, cache, 270, 3, 12, preview=True)
        subprocess.run(core.graph_args(args, self.root / "cache.ffgraph"), check=True)
        for path in (out, cache):
            data = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )
            n = len(ref[0])
            self.assertEqual(len(data), n * 12)
            for i, rgb in enumerate(ref):
                samples = zip(rgb[::79], data[i * n : (i + 1) * n : 79])
                errors = [abs(a - b) for a, b in samples]
                self.assertLess(sum(errors) / len(errors), 6, (path, i))

    def test_controls(self):
        w = self.window([self.clip])
        panel = w.effectPanel
        panel.reveal()
        w.seek(12)
        w.visuals.put("ffmpeg.gblur")
        p = panel.rows[0].fields[0]
        p.field.setValue(1)
        p.diamond.setFocus()
        QTest.keyClick(p.diamond, Qt.Key_Space)
        self.assertFalse(w.playing)
        self.assertTrue(p.animated)
        self.assertTrue(effects.is_stack(w.d[0]))
        w.seek(60)
        p.field.setValue(17)
        original = deepcopy(w.d)
        w.seek(36)
        self.assertEqual(p.field.value(), 9)
        QTest.keyClick(p.field, Qt.Key_Right)
        self.assertEqual(core.keyframes(w.d[0]), [12, 36, 60])
        self.assertEqual(p.slider.value(), 10)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, original)
        self.assertEqual(p.field.value(), 9)
        p.prev.click()
        self.assertEqual(w.f, 12)
        self.assertTrue(p.segment.isEnabled())
        p.next.click()
        self.assertEqual(w.f, 60)
        w.line.setFocus()
        QTest.qWait(80)
        r = w.line.bounds(w.d[0])
        start = QPoint(w.line.x(60), r.bottom() - 9)
        dest = QPoint(w.line.x(70), r.bottom() - 9)
        QTest.mousePress(w.line, Qt.LeftButton, pos=start)
        QTest.mouseMove(w.line, dest)
        QTest.mouseRelease(w.line, Qt.LeftButton, pos=dest)
        self.assertEqual(core.keyframes(w.d[0]), [12, 70])
        self.assertEqual(w.f, 70)
        w.history(w.undo, w.redo)
        panel.rows[0].toggle.click()
        self.assertFalse(p.diamond.isEnabled())
        self.assertFalse(core.keyframes(w.d[0]))
        w.history(w.undo, w.redo)
        w.line.lockTrack(0)
        self.assertFalse(p.diamond.isEnabled())
        w.line.lockTrack(0)
        panel.rows[0].remove.click()
        self.assertFalse(core.keyframes(w.d[0]))
        w.history(w.undo, w.redo)
        self.assertEqual(core.keyframes(w.d[0]), [12, 60])


if __name__ == "__main__":
    unittest.main()

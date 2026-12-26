"""Selective effect paste, animation isolation and real Qt dialog interactions."""

import json
import unittest
from copy import deepcopy

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QScrollArea,
)

import core
import effects
from bench_seek import wait
from test_effect_keys import add_animation, pixels
from test_v031 import EditorFixture
from test_workspace import capture


def paste(doc, source, ids=None, mode="replace", channels=None):
    return core.edit(
        doc,
        "batch",
        action="attributes",
        indices=list(range(len(doc))),
        source=source,
        effect_ids=ids,
        effect_mode=mode,
        channels=channels or ["fx"],
    )


class EffectPaste(EditorFixture, unittest.TestCase):
    def source(self):
        d, first = add_animation(
            self.d, effects.FX["柔焦"], [(1, 3), (17, 15), (59, 2)], "smooth"
        )
        d = core.edit(d, "interval", frame=17, channel=first, mode=[17, 50, 60, 90])
        d, second = add_animation(d, effects.FX["柔焦"], [(4, 11), (16, 8)], "hold")
        d = core.edit(d, "effect_enable", instance=d[0]["fx"][1]["id"], enabled=False)
        d = core.edit(d, "effect_add", type_id="ffmpeg.mono")
        return d[0], first, second

    def test_append_duplicate_ids_trim_curves_and_round_trip(self):
        source, first, second = self.source()
        ids = [r["id"] for r in source["fx"]]
        trimmed = core.edit([source], "trim", left=8, right=70)[0]
        targets = [dict(source, track=i, start=22, length=80) for i in (0, 1)]
        before = deepcopy(targets)
        d = paste(targets, trimmed, [ids[1], ids[0]], "append", ["scale", "fx"])
        self.assertEqual(targets, before)
        for c in d:
            self.assertEqual(c["fx"][:3], source["fx"])
            self.assertEqual(len(c["fx"]), 5)
            self.assertFalse(c["fx"][4]["enabled"])
            for old, row in zip([first, second], c["fx"][3:]):
                new = effects.channel(row, effects.FX["柔焦"].parameters[0])
                self.assertNotEqual(old, new)
                self.assertEqual(c["keys"][old], source["keys"][old])
                self.assertEqual(c["curves"][new], source["curves"][old])
                for f in range(62):
                    self.assertEqual(
                        core.value_at(c, 22 + f, new),
                        core.value_at(trimmed, 8 + f, old),
                    )
            for f in range(62):
                self.assertEqual(
                    core.value_at(c, 22 + f, "scale"),
                    core.value_at(trimmed, 8 + f, "scale"),
                )
        repeated = paste(d, trimmed, [ids[0]], "append")
        self.assertEqual(len({r["id"] for r in repeated[0]["fx"]}), 6)
        path = self.root / "append.lilier"
        core.save(path, repeated)
        self.assertEqual(
            core.check(core.unpack(json.loads(path.read_text()))), repeated
        )

    def test_partial_replace_preserves_unselected_clip_and_base_channels(self):
        source, first, second = self.source()
        doc = [source, dict(source, track=1)]
        d = core.edit(
            doc,
            "batch",
            action="attributes",
            indices=[1],
            source=0,
            channels=["fx"],
            effect_ids=[source["fx"][1]["id"]],
        )
        self.assertEqual(d[0], source)
        self.assertEqual(d[1]["fx"], source["fx"][1:2])
        for table in ("curves", "keys", "intervals"):
            self.assertNotIn(first, d[1][table])
        self.assertEqual(d[1]["keys"][second], source["keys"][second])
        self.assertEqual(d[1]["keys"]["scale"], source["keys"]["scale"])
        self.assertFalse(effects.active(d[1]))
        self.assertEqual(paste(d, self.clip)[0]["fx"], [])

    def test_legacy_parameters_and_render_order(self):
        old = core.edit([self.clip], "set", fx=["柔焦", "反色", "柔焦"])
        old = core.edit(old, "effect_param", key="ffmpeg.gblur.sigma", value=9)
        old = core.edit(old, "effect_param", key="ffmpeg.negate.mix", value=40)
        d = paste([self.clip], old[0], ["legacy-2"])
        self.assertEqual(d[0]["fx"], ["柔焦"])
        self.assertEqual(d[0]["fx_params"], {"ffmpeg.gblur.sigma": 9})
        d = paste(d, old[0], ["legacy-1"], "append")
        self.assertEqual([r["params"] for r in d[0]["fx"]], [{"sigma": 9}, {"mix": 40}])
        self.assertNotIn("fx_params", d[0])
        source, _, _ = self.source()
        d = paste(d, source, [source["fx"][0]["id"]], "append")
        reference, _ = add_animation(
            [dict(old[0], fx=["柔焦", "反色"])],
            effects.FX["柔焦"],
            [(1, 3), (17, 15), (59, 2)],
            "smooth",
        )
        self.assertTrue(
            pixels(d, 2, 12, self.root) == pixels(reference, 2, 12, self.root)
        )

    def test_invalid_selection_is_atomic(self):
        source, _, _ = self.source()
        uid = source["fx"][0]["id"]
        for ids in ([], [uid, uid], ["missing"], uid, [False], [{}]):
            with self.assertRaises(ValueError):
                paste([self.clip], source, ids)
        with self.assertRaises(ValueError):
            paste([self.clip], source, [uid], "unknown")
        with self.assertRaises(ValueError):
            paste([self.clip], self.clip, None, "append")
        with self.assertRaises(ValueError):
            paste([self.clip], source, [uid], "append", ["scale"])
        targets = core.edit([self.clip], "detach", track=1)
        before = deepcopy(targets)
        with self.assertRaises(ValueError):
            paste(targets, source, [uid], "append")
        self.assertEqual(targets, before)

    def test_group_snapshot_when_source_is_a_target(self):
        source, first, _ = self.source()
        uid = source["fx"][0]["id"]
        targets = [source, dict(self.clip, track=1, fx=["增亮"])]
        grouped = core.edit(targets, "batch", action="group", indices=[0, 1])
        with self.assertRaises(ValueError):
            core.edit(
                grouped,
                "batch",
                action="attributes",
                indices=[0],
                source=0,
                channels=["fx"],
                effect_ids=[uid],
                effect_mode="append",
            )
        result = paste(grouped, 0, [uid], "append")
        self.assertEqual([len(c["fx"]) for c in result], [4, 2])
        self.assertEqual(result[0]["group"], result[1]["group"])
        for clip in result:
            key = effects.channel(clip["fx"][-1], effects.FX["柔焦"].parameters[0])
            self.assertEqual(clip["keys"][key], source["keys"][first])
            self.assertNotEqual(key, first)
        changed = core.edit(result, "batch", action="ungroup", indices=[0, 1])
        changed = core.edit(
            changed, "effect_remove", instance=changed[0]["fx"][-1]["id"]
        )
        self.assertEqual(changed[0], source)
        self.assertEqual(len(changed[1]["fx"]), 2)

    def dialog(self, w, visit):
        results = []

        def interact():
            dlg = QApplication.activeModalWidget()
            try:
                ok = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                visit(dlg, ok)
                results.append(None)
            except Exception as exc:  # noqa: BLE001 - re-raise outside the Qt callback
                results.append(exc)
            finally:
                if dlg and dlg.isVisible():
                    dlg.reject()

        self.assertTrue(w.pasteAttrs.isEnabled())
        QTest.qWait(100)
        w.activateWindow()
        w.line.setFocus()
        wait(
            lambda: (
                w.isActiveWindow()
                and w.line.hasFocus()
                and not QApplication.activeModalWidget()
            )
        )
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(interact)
        timer.start(100)
        QTest.keyClick(w.line, Qt.Key_V, Qt.ControlModifier | Qt.ShiftModifier)
        timer.stop()
        self.assertTrue(results)
        if results[0]:
            raise results[0]

    def test_editor_shortcut_cancel_append_lock_and_undo(self):
        source, _, _ = self.source()
        w = self.window([source])
        w.activateWindow()
        w.line.setFocus()
        wait(lambda: w.isActiveWindow() and w.line.hasFocus())
        QTest.keyClick(w.line, Qt.Key_C, Qt.ControlModifier | Qt.ShiftModifier)
        self.assertEqual(w.attr_source, source)
        targets = [dict(self.clip, track=i, fx=["增亮"]) for i in (0, 1)]
        w.replace(targets, None, targets)
        w.selectAllClips()
        w.seek(24)
        w.line.lockTrack(1)
        self.assertFalse(w.pasteAttrs.isEnabled())
        w.line.lockTrack(1)
        w.selectAllClips()
        self.dialog(w, lambda dlg, ok: QTest.keyClick(dlg, Qt.Key_Escape))
        self.assertEqual(w.d, targets)
        self.assertFalse(w.undo)

        def append(dlg, ok):
            self.assertIn("共 2 个", dlg.findChild(QLabel, "pasteSummary").text())
            for name in ["attr_scale", "pasteEffect_1"]:
                box = dlg.findChild(QCheckBox, name)
                box.setFocus()
                QTest.keyClick(box, Qt.Key_Space)
            mode = dlg.findChild(QComboBox, "pasteEffectMode")
            mode.setFocus()
            QTest.keyClick(mode, Qt.Key_Down)
            self.assertEqual(mode.currentData(), "append")
            self.assertIn("每段追加 2 个", dlg.findChild(QLabel, "pasteSummary").text())
            QTest.keyClick(mode, Qt.Key_Return)

        self.dialog(w, append)
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.f, 24)
        for c in w.d:
            self.assertEqual(
                [r["type"] for r in c["fx"]],
                ["ffmpeg.brighten", "ffmpeg.gblur", "ffmpeg.mono"],
            )
            self.assertNotIn("scale", c["keys"])
        result = w.d
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, targets)
        self.assertEqual(w.selection(), {0, 1})
        w.history(w.redo, w.undo)
        self.assertEqual(w.d, result)

    def test_many_rows_keyboard_scroll_and_empty_selection(self):
        w = self.window([])
        self.assertFalse(w.pasteAttrs.isEnabled())
        d = [dict(self.clip, fx=["黑白", "柔焦"] * 7)]
        w.replace(d, None, d)
        w.copy_attributes()
        w.replace([self.clip], None, [self.clip])

        def visit(dlg, ok):
            toggle = next(
                b
                for b in dlg.findChildren(QPushButton)
                if b.accessibleName() == "全不选效果"
            )
            QTest.mouseClick(toggle, Qt.LeftButton)
            self.assertFalse(ok.isEnabled())
            self.assertFalse(dlg.findChild(QComboBox).isEnabled())
            for _ in range(14):
                QTest.keyClick(QApplication.focusWidget(), Qt.Key_Tab)
            last = dlg.findChild(QCheckBox, "pasteEffect_13")
            self.assertTrue(last.hasFocus())
            QTest.keyClick(last, Qt.Key_Space)
            QTest.qWait(60)
            scroll = dlg.findChild(QScrollArea)
            self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
            self.assertGreater(scroll.verticalScrollBar().value(), 0)
            self.assertTrue(
                scroll.viewport()
                .rect()
                .contains(last.mapTo(scroll.viewport(), last.rect().bottomRight()))
            )
            capture(dlg, f"paste-many-{dlg.devicePixelRatio()}")
            self.assertTrue(ok.isEnabled())
            QTest.mouseClick(ok, Qt.LeftButton)

        self.dialog(w, visit)
        self.assertEqual(w.d[0]["fx"], ["柔焦"])

    def test_dialog_rechecks_targets(self):
        w = self.window([self.source()[0]])
        w.copy_attributes()
        targets = [dict(self.clip, track=i) for i in (0, 1)]
        w.replace(targets, None, targets)
        w.selectAllClips()

        def change_selection(dlg, ok):
            w.multi.clear()
            w.refresh()
            QTest.mouseClick(ok, Qt.LeftButton)

        self.dialog(w, change_selection)
        self.assertEqual(w.d, targets)
        self.assertFalse(w.undo)

    def test_audio_and_clear(self):
        w = self.window([self.source()[0]])
        w.copy_attributes()
        targets = core.edit([self.clip], "detach", track=1)
        w.replace(targets, None, targets)
        w.selectAllClips()
        self.assertFalse(w.pasteAttrs.isEnabled())
        # A video with sound and an audio-only target can share gain.
        targets = [self.clip, targets[1]]
        w.replace(targets, None, targets)
        w.selectAllClips()

        def audio(dlg, ok):
            self.assertFalse(dlg.findChild(QCheckBox, "pasteEffect_0").isEnabled())
            self.assertFalse(ok.isEnabled())
            capture(dlg, f"paste-audio-{dlg.devicePixelRatio()}")

        self.dialog(w, audio)
        w.replace([self.clip], None, [self.clip])
        w.copy_attributes()
        d = [self.source()[0]]
        w.replace(d, None, d)

        def clear(dlg, ok):
            self.assertFalse(ok.isEnabled())
            box = dlg.findChild(QCheckBox, "attr_fx")
            box.setFocus()
            QTest.keyClick(box, Qt.Key_Space)
            capture(dlg, f"paste-clear-{dlg.devicePixelRatio()}")
            QTest.mouseClick(ok, Qt.LeftButton)

        self.dialog(w, clear)
        self.assertFalse(w.d[0]["fx"])
        self.assertEqual(set(w.d[0]["keys"]), {"scale"})


if __name__ == "__main__":
    unittest.main()

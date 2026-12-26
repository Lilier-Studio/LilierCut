"""Frame-level and native interaction tests for ripple, roll and insertion."""

import json
import os
import unittest
from copy import deepcopy

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialogButtonBox,
    QLabel,
    QSpinBox,
)

from bench_seek import wait
from core import check, duration, edit, keyframes, save, source_tick, unpack
from test_effect_keys import pixels
from test_v031 import EditorFixture
from test_workspace import capture
from timeline import tc


def starts(doc):
    return [clip["start"] for clip in doc]


def ripple(doc, *indices):
    return edit(doc, "batch", action="ripple", indices=list(indices))


class CutModes(EditorFixture, unittest.TestCase):
    def lane(self, track=0):
        return [
            dict(self.clip, start=i * 40, src=20 + i * 8, length=40, track=track)
            for i in range(4)
        ]

    def test_ripple_unordered_multiple_tracks_and_gaps(self):
        doc = self.lane() + self.lane(1)
        doc[2]["start"] += 7
        doc[3]["start"] += 10
        doc.reverse()
        before = deepcopy(doc)
        result = ripple(doc, 7, 5, 2)
        self.assertEqual(starts(result), [80, 40, 0, 50, 0])
        self.assertEqual(doc, before)
        self.assertEqual(ripple(doc, 6), edit(doc, "ripple", 6))
        self.assertFalse(ripple(doc, *range(len(doc))))
        for ids in [[], [0, 0], [True], [8]]:
            with self.assertRaises(ValueError):
                ripple(doc, *ids)

    def test_group_protection_and_transitions(self):
        doc = self.lane() + self.lane(1)
        d = edit(doc, "batch", action="group", indices=[2, 6])
        for ids in ([0], [2], [2, 4]):
            with self.assertRaises(ValueError):
                ripple(d, *ids)
        self.assertEqual(starts(ripple(d, 2, 6)), [0, 40, 80] * 2)
        for op, args in [
            ("ripple_trim", {"side": "right", "delta": 3}),
            ("roll", {"side": "right", "delta": 1}),
            ("magnetic_move", {"frame": 150, "track": 0}),
        ]:
            with self.assertRaises(ValueError):
                edit(d, op, 1, **args)
        d = edit(doc, "transition", indices=[1, 2], kind="dissolve", frames=9)
        self.assertIn("transition_out", ripple(d, 0)[0])
        self.assertNotIn("transition_out", ripple(d, 2)[1])
        with self.assertRaises(ValueError):
            edit(d, "roll", 1, side="right", delta=2)
        with self.assertRaises(ValueError):
            edit(d, "magnetic_move", 0, track=0, frame=79)

    def test_ripple_trim_head_tail_and_source(self):
        d = self.lane() + self.lane(1)
        d = edit(d, "key", 0, channel="scale", frame=12, value=87)
        head = edit(d, "ripple_trim", side="left", delta=8)
        self.assertEqual(starts(head), [0, 32, 72, 112, 0, 40, 80, 120])
        self.assertEqual(head[0]["src"], 28)
        self.assertEqual(keyframes(head[0], "scale"), [4])
        self.assertEqual(edit(head, "ripple_trim", side="left", delta=-8), d)
        extended = edit(d, "ripple_trim", side="left", delta=-20)
        self.assertEqual(
            (extended[0]["start"], extended[0]["src"], extended[0]["length"]),
            (0, 0, 60),
        )
        tail = edit(d, "ripple_trim", 1, side="right", delta=9)
        self.assertEqual(starts(tail), [0, 40, 89, 129, 0, 40, 80, 120])
        self.assertEqual(tail[1]["length"], 49)
        self.assertEqual(tail[1]["src"], d[1]["src"])
        self.assertEqual(edit(tail, "ripple_trim", 1, side="right", delta=-9), d)

    def test_roll_both_handles_keep_outer_range(self):
        d = self.lane()
        for delta in (-18, -1, 1, 17):
            a = edit(d, "roll", 1, side="right", delta=delta)
            self.assertEqual(a, edit(d, "roll", 2, side="left", delta=delta))
            self.assertEqual(duration(a), duration(d))
            self.assertEqual(a[2]["src"], d[2]["src"] + delta)
            self.assertEqual(a[1]["length"] + a[2]["length"], 80)
            self.assertEqual(a[2]["start"], 80 + delta)
            self.assertEqual(edit(a, "roll", 2, side="left", delta=-delta), d)

    def test_invalid_edges_fail_without_mutation(self):
        d = self.lane()
        original = deepcopy(d)
        for op in ("roll", "ripple_trim"):
            for side, delta in [
                ("left", 40),
                ("right", -40),
                ("right", 500),
                ("left", -70),
                ("right", False),
                ("none", 2),
                ("right", 0.2),
            ]:
                with self.assertRaises(ValueError):
                    edit(d, op, 1, side=side, delta=delta)
        gap = edit(d, "trim", 1, left=42)
        with self.assertRaises(ValueError):
            edit(gap, "roll", side="right", delta=1)
        self.assertEqual(d, original)

    def test_retimed_trim_and_metadata_roundtrip(self):
        d = edit(self.lane(), "speed", value=125)
        d = edit(d, "key", 0, channel="gain", frame=10, value=35)
        d = edit(d, "mark", side="in", frame=3)
        d = edit(d, "captions", rows=[[10, 20, "原位置"]])
        head = edit(d, "ripple_trim", side="left", delta=7)
        self.assertEqual(source_tick(head[0], 0), source_tick(d[0], 7))
        self.assertEqual(keyframes(head[0], "gain"), [3])
        self.assertEqual(head[1]["start"], 33)
        self.assertEqual(head.captions, d.captions)
        self.assertEqual(head.marks, d.marks)
        p = self.root / "cut.lilier"
        save(p, head)
        self.assertEqual(check(unpack(json.loads(p.read_text()))), head)

    def test_magnetic_insert_reorder_and_cross_track(self):
        d = self.lane() + self.lane(1)
        after = edit(d, "magnetic_move", 0, track=0, frame=107)
        self.assertEqual(starts(after), [80, 0, 40, 120, 0, 40, 80, 120])
        self.assertEqual(edit(after, "magnetic_move", 0, track=0, frame=1), d)
        self.assertEqual(edit(d, "magnetic_move", 1, track=0, frame=79), d)
        cross = edit(d, "magnetic_move", 1, track=1, frame=42)
        self.assertEqual(starts(cross), [0, 40, 40, 80, 0, 80, 120, 160])
        self.assertEqual(cross[1]["track"], 1)
        empty = edit(d, "magnetic_move", 2, track=2, frame=121)
        self.assertEqual(empty[2]["start"], 0)
        self.assertEqual(empty[3]["start"], 80)
        for track, frame in [(-1, 1), (5, 1), (1, False), (1, -2)]:
            with self.assertRaises(ValueError):
                edit(d, "magnetic_move", track=track, frame=frame)

    def test_render_source_mapping(self):
        d = self.lane()[:2]
        for op, args, first, second in [
            ("roll", {"side": "right", "delta": 4}, (20, 44), (32, 36)),
            ("ripple_trim", {"side": "left", "delta": 4}, (24, 36), (28, 40)),
            ("magnetic_move", {"track": 0, "frame": 79}, (28, 40), (20, 40)),
        ]:
            after = edit(d, op, **args)
            cut = first[1]
            actual = pixels(after, cut - 2, 4, self.root)
            expected = pixels([self.clip], first[0] + cut - 2, 2, self.root)
            expected += pixels([self.clip], second[0], 2, self.root)
            self.assertTrue(actual == expected, op)

    def editor(self, doc):
        w = self.window(doc)
        size = os.getenv("CUT_SIZE", "1366x768")
        w.setFixedSize(*map(int, size.split("x")))
        w.fit()
        w.seek(29)
        w.activateWindow()
        w.line.setFocus()
        wait(lambda: w.line.hasFocus() and w.isActiveWindow())
        QTest.qWait(120)
        return w

    def snap(self, w, name, widget=None):
        QTest.qWait(55)
        capture(widget or w, f"cuts-{w.width()}-{w.devicePixelRatio()}-{name}")

    def drag(self, w, i, side, delta, track=0):
        line = w.line
        rect = line.bounds(w.d[i])
        x = {
            "left": rect.left() + 2,
            "right": rect.right() - 2,
            "move": rect.center().x(),
        }[side]
        start = QPoint(x, rect.center().y())
        end = start + QPoint(
            round(w.z * delta), line.y(track) - line.y(w.d[i]["track"])
        )
        QTest.mousePress(line, Qt.LeftButton, pos=start)
        QTest.mouseMove(line, end)
        QTest.qWait(25)
        return end

    def test_drag_modes_cancel_undo_and_lock(self):
        d = self.lane()
        w = self.editor(d)
        line = w.line
        self.snap(w, "normal")
        for key, mode, expected in [
            (Qt.Key_B, "ripple_trim", [0, 46, 86, 126]),
            (Qt.Key_R, "roll", [0, 46, 80, 120]),
        ]:
            QTest.keyClick(line, key)
            self.assertEqual(w.cutMode.currentData(), mode)
            end = self.drag(w, 0, "right", 6)
            self.assertEqual(len(line.ghosts), 4 if key == Qt.Key_B else 2)
            self.snap(w, mode)
            QTest.keyClick(line, Qt.Key_Escape)
            QTest.mouseRelease(line, Qt.LeftButton, pos=end)
            self.assertEqual(w.d, d)
            self.assertEqual(w.f, 29)
            end = self.drag(w, 0, "right", 6)
            QTest.mouseRelease(line, Qt.LeftButton, pos=end)
            self.assertEqual(starts(w.d), expected)
            self.assertEqual(w.f, 45 if key == Qt.Key_B else 46)
            self.assertEqual(w.clock.text(), tc(w.f))
            self.assertEqual(len(w.undo), 1)
            QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
            self.assertEqual(w.d, d)
            self.assertEqual(w.f, 29)
        end = self.drag(w, 0, "left", 5)
        self.assertTrue(line.invalid)
        self.snap(w, "invalid")
        QTest.mouseRelease(line, Qt.LeftButton, pos=end)
        self.assertEqual(w.d, d)
        QTest.keyClick(line, Qt.Key_G)
        line.lockTrack(1)
        end = self.drag(w, 0, "move", 70, 1)
        self.assertTrue(line.invalid)
        QTest.mouseRelease(line, Qt.LeftButton, pos=end)
        self.assertEqual(w.d, d)
        line.lockTrack(1)
        end = self.drag(w, 0, "move", 85)
        self.snap(w, "magnetic")
        QTest.mouseRelease(line, Qt.LeftButton, pos=end)
        self.assertEqual(starts(w.d), [80, 0, 40, 120])
        self.assertEqual(w.f, 80)
        end = self.drag(w, 0, "move", 0, 1)
        QTest.mouseRelease(line, Qt.LeftButton, pos=end)
        self.assertEqual(w.d[0]["track"], 1)
        self.assertEqual(w.d[3]["start"], 80)
        QTest.keyClick(line, Qt.Key_V)
        self.assertEqual(w.cutMode.currentData(), "normal")

    def test_multi_delete_and_magnetic_delete(self):
        d = self.lane() + self.lane(1)
        w = self.editor(d)
        line = w.line
        for j in [2, 5]:
            QTest.mouseClick(
                line, Qt.LeftButton, Qt.ControlModifier, line.bounds(d[j]).center()
            )
        self.assertEqual(w.selection(), {0, 2, 5})
        line.lockTrack(1)
        self.assertFalse(w.editBtns[3].isEnabled())
        line.lockTrack(1)
        QTest.keyClick(line, Qt.Key_Delete, Qt.ShiftModifier)
        self.assertEqual(starts(w.d), [0, 40, 0, 40, 80])
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertEqual(w.selection(), {0, 2, 5})
        QTest.keyClick(line, Qt.Key_Escape)
        QTest.keyClick(line, Qt.Key_G)
        self.assertEqual(w.editBtns[2].text(), "磁性删除")
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertEqual(starts(w.d), [0, 40, 80, 120, 0, 40, 80])
        w.replace([], None, [])
        self.assertFalse(w.cutAction.isEnabled())
        self.assertFalse(w.editBtns[3].isEnabled())
        self.assertEqual(w.cutMode.currentData(), "normal")
        self.snap(w, "empty")

    def test_roll_snap_alt_focus_loss_and_input_shortcuts(self):
        w = self.editor(self.lane())
        line = w.line
        w.z = 4
        w.seek(46)
        QTest.keyClick(line, Qt.Key_R)
        end = self.drag(w, 0, "right", 5)
        self.assertEqual(line.hint["length"], 46)
        QApplication.sendEvent(
            line,
            QMouseEvent(
                QEvent.MouseMove,
                end.toPointF(),
                line.mapToGlobal(end).toPointF(),
                Qt.NoButton,
                Qt.LeftButton,
                Qt.AltModifier,
            ),
        )
        self.assertEqual(line.hint["length"], 45)
        w.search.setFocus()
        QTest.qWait(55)
        self.assertIsNone(line.drag)
        QTest.mouseRelease(line, Qt.LeftButton, pos=end)
        QTest.keyClicks(w.search, "gbrv")
        QTest.keyClick(w.search, Qt.Key_Delete, Qt.ShiftModifier)
        self.assertEqual(w.cutMode.currentData(), "roll")
        self.assertFalse(w.undo)
        self.assertEqual(w.f, 46)
        self.assertEqual(w.d, self.lane())

    def test_magnetic_head_trim_redo_and_select_all(self):
        w = self.editor(self.lane())
        line = w.line
        QTest.keyClick(line, Qt.Key_G)
        end = self.drag(w, 1, "left", 6)
        QTest.mouseRelease(line, Qt.LeftButton, pos=end)
        self.assertEqual(starts(w.d), [0, 40, 74, 114])
        self.assertEqual(w.d[1]["src"], 34)
        self.assertEqual(w.f, 40)
        changed = w.d
        w.history(w.undo, w.redo)
        self.assertEqual(w.f, 29)
        w.history(w.redo, w.undo)
        self.assertEqual(w.d, changed)
        self.assertEqual(w.f, 40)
        w.selectAllClips()
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertFalse(w.d)
        self.assertEqual(w.f, 0)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, changed)
        self.assertEqual(w.selection(), set(range(4)))

    def test_mode_choice_and_dialog_cancel(self):
        w = self.editor(self.lane())
        choice = w.cutMode
        self.assertTrue(choice.isVisible())
        QTest.mouseMove(choice)
        self.snap(w, "hover", choice)
        choice.setFocus()
        QTest.keyClick(choice, Qt.Key_Down)
        self.assertEqual(choice.currentData(), "ripple_trim")
        self.assertTrue(w.cutModes[1].isChecked())
        choice.showPopup()
        self.snap(w, "choices", choice.view().window())
        choice.hidePopup()
        w.line.setFocus()
        QTest.qWait(100)
        visited = []

        def cancel():
            dlg = QApplication.activeModalWidget()
            if dlg:
                visited.append(dlg.findChild(QComboBox).currentData())
                QTest.keyClick(dlg, Qt.Key_Escape)

        QTimer.singleShot(100, cancel)
        w.cutAction.trigger()
        self.assertEqual(visited, ["ripple_trim"])
        self.assertFalse(w.undo)
        self.assertEqual(w.d, self.lane())

    def test_precise_input_and_context(self):
        w = self.editor(self.lane())
        line = w.line
        seen = []

        def visit():
            dlg = QApplication.activeModalWidget()
            try:
                ok = dlg.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok)
                seen.append(ok.isEnabled())
                delta, track, frame = dlg.findChildren(QSpinBox)
                mode, side = dlg.findChildren(QComboBox)
                delta.setValue(-40)
                seen.append(ok.isEnabled())
                self.snap(w, "error", dlg)
                mode.setCurrentIndex(2)
                track.setValue(2)
                frame.setValue(24)
                seen.append(ok.isEnabled())
                self.snap(w, "insert", dlg)
                mode.setCurrentIndex(1)
                side.setCurrentIndex(0)
                delta.setValue(0)
                delta.setFocus()
                QTest.keyClick(delta, Qt.Key_Up)
                seen.append(dlg.findChild(QLabel, "cutStatus").text())
                self.snap(w, "precise", dlg)
                QTest.mouseClick(ok, Qt.LeftButton)
            finally:
                if dlg and dlg.isVisible():
                    dlg.reject()

        QTimer.singleShot(130, visit)
        QTest.keyClick(line, Qt.Key_E, Qt.ControlModifier | Qt.AltModifier)
        self.assertEqual(seen[:3], [False, False, True])
        self.assertIn("影响 2 段", seen[-1])
        self.assertEqual(starts(w.d), [0, 41, 80, 120])
        QTest.qWait(100)

        def menu():
            popup = QApplication.activePopupWidget()
            if popup:
                seen.append(w.cutAction in popup.actions())
                self.snap(w, "context", popup)
                popup.close()

        QTimer.singleShot(130, menu)
        QTest.mouseClick(line, Qt.RightButton, pos=line.bounds(w.d[0]).center())
        self.assertIs(seen[-1], True)


if __name__ == "__main__":
    unittest.main()

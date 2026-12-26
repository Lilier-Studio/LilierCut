"""Staggered UHD planning, multi-track splice fidelity and native clip groups."""

from copy import deepcopy
import array
import json
import subprocess
import unittest

from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtWidgets import QApplication, QDockWidget
from PySide6.QtTest import QTest

from bench_seek import wait
from bench_uhd import staggered_cuts
from core import check, command, edit, expand_selection, preview_layers, save, unpack
from preview import Preview, decode, key_for, versions_for
from test_v031 import EditorFixture
from test_workspace import capture, hover


def batch(d, ids, action, **kw):
    return edit(d, "batch", indices=ids, action=action, **kw)


class Revision(EditorFixture, unittest.TestCase):
    def clips(self):
        return [
            dict(
                self.clip,
                track=i,
                start=[0, 25, 55][i],
                length=[84, 72, 64][i],
                scale=100 - 20 * i,
                x=120 * i,
                opacity=80,
            )
            for i in range(3)
        ]

    def test_budget(self):
        clips = []
        for i in range(5):
            path = self.root / f"plan{i}.mp4"
            path.touch()
            clips.append(
                dict(
                    self.clip,
                    path=str(path),
                    track=i,
                    proxy_ok=True,
                    total=600,
                    length=600,
                )
            )
        d = staggered_cuts(clips)
        self.assertEqual(len(d), 44)
        pv = Preview(self.window([]))
        pv.reader = True
        pv.reset(d, 540)
        for at in (0, 300):
            self.assertEqual(len(pv.spans_for(pv.segment(at))), 20)
            self.assertEqual(len(list(preview_layers(d, at, 300))), 5)
            self.assertEqual(
                command(
                    d, "plan%d.mkv", 540, at, 300, preview=True, segment_frames=15
                ).count("-i"),
                5,
            )
        pv.reader = None
        self.assertEqual(len(pv.spans_for(pv.segment(0))), 8)
        old = pv.ranges
        grouped = batch(d, [0, 12], "group")
        pv.reset(grouped, 540)
        self.assertIs(pv.ranges, old)
        self.assertEqual(
            key_for(grouped, 0, 120, 540, versions_for(grouped)),
            key_for(d, 0, 120, 540, versions_for(d)),
        )
        self.assertEqual(len(list(preview_layers(grouped, 0, 300))), 5)
        pv.reset([dict(c, cut_30=False) for c in d], 540)
        self.assertEqual(len(pv.spans_for(pv.segment(0))), 5)

    def test_staggered_pixels_and_pcm(self):
        d = staggered_cuts(
            [
                dict(
                    self.clip,
                    track=i,
                    gain=15,
                    scale=100 - i * 10,
                    opacity=80,
                    proxy_ok=True,
                )
                for i in range(5)
            ]
        )

        def render(fold):
            path = str(self.root / f"stagger-{fold}-%d.mkv")
            cmd = command(
                [dict(c, cut_30=fold) for c in d],
                path,
                180,
                0,
                150,
                preview=True,
                segment_frames=15,
            )
            subprocess.run(cmd, check=True)
            frames = []
            for i in range(10):
                frames.extend(decode(path % i, 0, 15))
            self.assertEqual(len(frames), 150)
            return frames

        baseline = render(False)
        optimized = render(True)
        for i, ((a, p), (b, q)) in enumerate(zip(baseline, optimized)):
            self.assertEqual(len(p), len(q))
            self.assertLessEqual(
                max(
                    abs(x - y) for x, y in zip(array.array("h", p), array.array("h", q))
                ),
                3,
                i,
            )
            self.assertLessEqual(
                max(
                    abs(x - y)
                    for u in range(10, 320, 24)
                    for v in range(10, 180, 18)
                    for x, y in zip(
                        a.pixelColor(u, v).getRgb(), b.pixelColor(u, v).getRgb()
                    )
                ),
                5,
                i,
            )

    def test_groups(self):
        d = self.clips()
        d = edit(d, "detach", track=3)
        before = deepcopy(d)
        a = batch(d, [0, 3], "group")
        a = batch(a, [1, 2], "group")
        self.assertEqual(d, before)
        self.assertEqual(expand_selection(a, [3]), {0, 3})
        self.assertEqual(expand_selection(a, [1, 3]), set(range(4)))
        duplicate = batch(a, [0, 1, 2, 3], "duplicate")
        self.assertEqual([c["group"] for c in duplicate], [1, 2, 2, 1, 3, 4, 4, 3])
        shifted = batch(duplicate, [4, 7], "move", frames=7)
        self.assertEqual(shifted[:4], a)
        self.assertEqual(shifted[4]["start"], shifted[7]["start"])
        self.assertEqual(batch(shifted, [4, 5, 6, 7], "delete"), a)
        combined = batch(a, [0, 1, 2, 3], "group")
        self.assertEqual(len({c["group"] for c in combined}), 1)
        self.assertEqual(batch(combined, [0, 1, 2, 3], "ungroup"), d)
        for action in ["duplicate", "delete", "move", "group", "ungroup", "attributes"]:
            with self.assertRaises(ValueError):
                batch(a, [0, 1], action)
        for op in (
            "split",
            "trim",
            "set",
            "speed",
            "detach",
            "ripple",
            "join",
            "duplicate",
            "delete",
        ):
            with self.assertRaises(ValueError):
                edit(a, op)
        for group in (True, 0, -1, 1.5, {}, None):
            with self.assertRaises(ValueError):
                check([dict(c, group=group) for c in d])
        with self.assertRaises(ValueError):
            check([dict(d[0], group=1)])
        with self.assertRaises(ValueError):
            batch(d, [0], "group")
        with self.assertRaises(ValueError):
            edit(
                [
                    dict(self.clip, length=4),
                    dict(self.clip, group=1, length=4, start=4),
                    dict(self.clip, group=1, track=1),
                ],
                "ripple",
            )
        path = self.root / "groups.lilier"
        save(path, shifted)
        self.assertEqual(check(unpack(json.loads(path.read_text()))), shifted)

    def test_linked_split(self):
        from core import source_tick, value_at

        d = edit(self.d, "speed", value=125)
        d = edit(d, "key", frame=7, channel="gain", value=35)
        d = edit(d, "key", frame=70, channel="gain", value=80)
        d = batch(edit(d, "detach", track=1), [0, 1], "group")
        frozen = deepcopy(d)
        for f in [0, 96, 1.5, True]:
            with self.assertRaises(ValueError):
                batch(d, [0, 1], "split", frame=f)
        split = batch(d, [0, 1], "split", frame=33)
        self.assertEqual(d, frozen)
        self.assertEqual([c["group"] for c in split], [1, 1, 2, 2])
        for i, ch in enumerate(["scale", "gain"]):
            for f in range(96):
                c = split[i + 2] if f >= 33 else split[i]
                self.assertEqual(source_tick(c, f - c["start"]), source_tick(d[i], f))
                self.assertEqual(value_at(c, f, ch), value_at(d[i], f, ch))
        with self.assertRaises(ValueError):
            batch(split, [0, 1, 2, 3], "split", frame=5)
        with self.assertRaises(ValueError):
            batch(self.clips(), [0, 1], "split", frame=42)
        right = batch(split, [2, 3], "move", frames=12)
        self.assertEqual(right[:2], split[:2])
        self.assertEqual([c["start"] for c in right[2:]], [45, 45])

    def test_editor(self):
        d = self.clips()
        w = self.window(d)
        line = w.line

        def center(j):
            return line.bounds(w.d[j]).center()

        def toggle(j):
            QTest.mouseClick(line, Qt.LeftButton, Qt.ControlModifier, pos=center(j))

        def undo():
            line.setFocus()
            QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)

        ctrl = Qt.ControlModifier
        both = ctrl | Qt.ShiftModifier
        self.assertFalse(w.groupBtn.isEnabled())
        toggle(1)
        w.seek(42)
        wait(lambda: w.currentKey in w.ram and bool(w.waves))
        key = w.currentKey
        self.assertTrue(w.groupBtn.isEnabled())
        w.fields["start"].setFocus()
        QTest.keyClick(w.fields["start"], Qt.Key_G, ctrl)
        self.assertEqual(w.d, d)
        line.setFocus()
        QTest.keyClick(line, Qt.Key_G, ctrl)
        self.assertTrue(w.ungroupBtn.isEnabled())
        self.assertFalse(w.groupBtn.isEnabled())
        self.assertEqual(w.currentKey, key)
        self.assertIn(key, w.ram)
        self.assertIn("组 1", line.accessibleDescription())
        QTest.mouseClick(line, Qt.LeftButton, pos=center(0))
        w.seek(42)
        QTest.qWait(80)
        capture(w, f"group034-{w.devicePixelRatio()}")
        self.assertEqual(w.selection(), {0, 1})
        self.assertEqual(w.f, 42)
        grouped = deepcopy(w.d)
        self.assertTrue(w.editBtns[0].isEnabled())
        w.seek(25)
        QTest.keyClick(line, Qt.Key_S)
        self.assertEqual(w.d, grouped)
        self.assertIn("共同区间", w.statusBar().currentMessage())
        w.seek(42)
        QTest.keyClick(line, Qt.Key_S)
        self.assertEqual(w.selection(), {3, 4})
        self.assertEqual(w.f, 42)
        self.assertEqual([c["group"] for c in w.d[3:]], [2, 2])
        wait(lambda: w.currentKey in w.ram)
        capture(line, f"split034-{w.devicePixelRatio()}")
        undo()
        self.assertEqual(w.d, grouped)
        self.assertEqual(w.selection(), {0, 1})
        toggle(2)
        self.assertEqual(w.selection(), {0, 1, 2})
        toggle(1)
        self.assertEqual(w.selection(), {2})
        capture(line, "inactive034")
        toggle(0)
        toggle(2)
        self.assertEqual(w.selection(), {0, 1})
        line.lockTrack(1)
        self.assertFalse(w.ungroupBtn.isEnabled())
        self.assertFalse(w.editBtns[0].isEnabled())
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertFalse(w.apply("set", start=5))
        hover(line, center(0) + QPoint(-12, 0))
        hover(line, center(0) + QPoint(12, 0))
        QTest.qWait(40)
        self.assertIn("锁定", line.toolTip())
        capture(w, "locked034")
        line.lockTrack(1)
        line.lockTrack(2)
        self.assertFalse(w.apply("set", track=1))
        line.lockTrack(2)
        self.assertEqual(w.d, grouped)
        hover(line, center(0) + QPoint(4, 0))
        QTest.qWait(55)
        self.assertIn("取消编组", line.toolTip())
        a = center(0)
        b = a + QPoint(round(5 * w.z), -line.row * 2)
        QTest.mousePress(line, Qt.LeftButton, pos=a)
        QTest.mouseMove(line, b)
        self.assertTrue(line.invalid)
        QTest.mouseRelease(line, Qt.LeftButton, pos=b)
        self.assertEqual(w.d, grouped)
        b = a + QPoint(round(5 * w.z), -line.row * 3)
        for cancel in (True, False):
            QTest.mousePress(line, Qt.LeftButton, pos=a)
            QTest.mouseMove(line, b)
            self.assertEqual(len(line.ghosts), 2)
            self.assertTrue(line.hint)
            if cancel:
                capture(line, "drag034")
                QTest.keyClick(line, Qt.Key_Escape)
            QTest.mouseRelease(line, Qt.LeftButton, pos=b)
            if cancel:
                self.assertEqual(w.d, grouped)
        self.assertEqual([(c["track"], c["start"]) for c in w.d[:2]], [(3, 5), (4, 30)])
        self.assertEqual(w.f, 5)
        undo()
        self.assertEqual(w.d, grouped)
        field = w.fields["start"]
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, "7")
        QTest.keyClick(field, Qt.Key_Return)
        self.assertEqual([c["start"] for c in w.d], [7, 32, 55])
        undo()
        QTest.keyClick(line, Qt.Key_D, ctrl)
        self.assertEqual(w.selection(), {3, 4})
        self.assertEqual(w.d[3]["group"], 2)
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertEqual(w.d, grouped)
        undo()
        undo()
        self.assertEqual(w.d, grouped)
        states = []

        def dismiss():
            menu = QApplication.activePopupWidget()
            if menu:
                states.append(w.ungroupBtn in menu.actions())
                QTest.mouseMove(menu, menu.actionGeometry(w.ungroupBtn).center())
                capture(menu, "menu034")
                QTest.keyClick(menu, Qt.Key_Escape)

        QTimer.singleShot(140, dismiss)
        QTest.mouseClick(line, Qt.RightButton, pos=center(0))
        self.assertEqual(states, [True])
        self.assertEqual(w.d, grouped)
        panel = w.findChild(QDockWidget, "属性")
        panel.setFloating(True)
        panel.resize(282, 410)
        QTest.qWait(65)
        capture(panel, "narrow034")
        self.assertEqual(w.propScroll.horizontalScrollBar().maximum(), 0)
        panel.setFloating(False)
        w.restoreState(w.defaultLayout)
        w.activateWindow()
        line.setFocus()
        QTest.qWait(95)
        QTest.keyClick(line, Qt.Key_G, both)
        self.assertEqual(w.d, d)
        self.assertEqual(w.selection(), {0, 1})
        undo()
        self.assertEqual(w.d, grouped)
        path = self.root / "groups-ui.lilier"
        save(path, w.d)
        w.replace([], None, [])
        self.assertFalse(w.groupBtn.isEnabled() or w.ungroupBtn.isEnabled())
        w.read(path)
        self.assertEqual(w.d, grouped)
        self.assertEqual(w.selection(), {0, 1})
        self.assertFalse(w.changed())


if __name__ == "__main__":
    unittest.main()

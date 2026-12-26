"""Native shortcuts and clip selection with disposable media and preferences."""

import json
import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app import Editor
from core import Project, edit
from point_editor import PointEditor
from shortcuts import DEFAULTS, LOCAL, ShortcutDialog, validate
from test_v031 import EditorFixture


class Preferences(EditorFixture, unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_dispatch(self):
        # Exercise Qt's real shortcut map without invoking file dialogs or
        # destructive commands. Every sequence must reach one unique action.
        class Watch(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Shortcut:
                    matches.append((obj.property("command"), event.isAmbiguous()))
                    return True
                return False

        w = self.window(self.d)
        matches = []
        watch = Watch(w)
        actions = w.shortcuts.actions
        for action in actions.values():
            action.installEventFilter(watch)
            action.setEnabled(True)
        w.line.setFocus()
        QTest.qWait(100)
        self.assertTrue(w.line.hasFocus())
        commands = list(actions)
        rotated = DEFAULTS.copy()
        for cmd, other in zip(commands, commands[1:] + commands[:1]):
            rotated[cmd] = DEFAULTS[other]
        rotated["remove_effect"] = rotated["delete"]
        for keys in (DEFAULTS, rotated):
            self.assertFalse(validate(keys, w.shortcuts.names))
            w.shortcuts.apply(keys)
            for cmd in commands:
                matches.clear()
                QTest.keySequence(w.line, QKeySequence(keys[cmd]))
                self.assertEqual(matches, [(cmd, False)], keys[cmd])

    def test_subsequence_preferences(self):
        w = self.window([])
        w.shortcuts.save(dict(DEFAULTS, import_media="Ctrl+K", normal="Q"))
        inner = Editor(self.root / "child", nested=True, preset_root=w.preset_root)
        self.addCleanup(self.cleanup, inner)
        self.assertEqual(inner.importAction.shortcut().toString(), "Ctrl+K")
        self.assertEqual(inner.cutModes[0].shortcut().toString(), "Q")
        self.assertIn("Ctrl+K", inner.view.button.toolTip())

    def test_shortcuts(self):
        w = self.window([])
        registry = w.shortcuts
        self.assertEqual(set(registry.actions) | set(LOCAL), set(DEFAULTS))
        self.assertEqual(
            {a for a in w.findChildren(QAction) if not a.shortcut().isEmpty()},
            set(registry.actions.values()),
        )
        self.assertTrue(
            any(a.menu() and a.menu().title() == "首选项" for a in w.fileMenu.actions())
        )
        opened = []

        def cancel():
            dialog = QApplication.activeModalWidget()
            opened.append(type(dialog))
            dialog.reject()

        QTimer.singleShot(60, cancel)
        w.shortcutAction.trigger()
        self.assertEqual(opened, [ShortcutDialog])
        dlg = ShortcutDialog(w)
        dlg.show()
        dlg.activateWindow()
        QTest.qWait(100)
        dlg.search.setText("NoSuchCommand")
        self.assertFalse(dlg.record.isEnabled())
        dlg.search.setText("分割")
        QTest.keyClick(dlg.search, Qt.Key_Return)
        self.assertEqual(dlg.current(), "split")
        self.assertTrue(dlg.record.hasFocus())
        QTest.keyClick(dlg.record, Qt.Key_N)
        self.assertFalse(dlg.save.isEnabled())
        self.assertIn("吸附", dlg.status.text())
        QTest.keyClick(dlg.record, Qt.Key_K, Qt.ControlModifier)
        self.assertEqual(dlg.draft["split"], "Ctrl+K")
        QTest.mouseClick(dlg.reset, Qt.LeftButton)
        self.assertFalse(dlg.save.isEnabled())
        dlg.search.setText("吸附")
        QTest.mouseClick(dlg.clear, Qt.LeftButton)
        self.assertFalse(dlg.draft["snap"])
        dlg.search.setText("分割")
        QTest.keyClick(dlg.record, Qt.Key_N)
        self.assertTrue(dlg.save.isEnabled())
        self.assertEqual(w.editBtns[0].shortcut().toString(), "S")
        QTest.mouseClick(dlg.save, Qt.LeftButton)
        self.assertEqual(
            json.loads(registry.path.read_text()), {"split": "N", "snap": ""}
        )
        self.assertIn("N", w.editBtns[0].toolTip())
        self.assertFalse(w.changed())
        w.close()

        w = self.window(self.d)
        w.seek(30)
        QTest.keyClick(w.line, Qt.Key_S)
        self.assertEqual(len(w.d), 1)
        w.search.setFocus()
        QTest.keyClick(w.search, Qt.Key_N)
        self.assertEqual(len(w.d), 1)
        self.assertEqual(w.search.text().lower(), "n")
        w.line.setFocus()
        QTest.keyClick(w.line, Qt.Key_N)
        self.assertEqual(len(w.d), 2)
        QTest.keyClick(w.line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(len(w.d), 1)
        dlg = ShortcutDialog(w)
        dlg.show()
        dlg.restore()
        QTest.keyClick(dlg.record, Qt.Key_Escape)
        self.assertFalse(dlg.isVisible())
        self.assertEqual(w.shortcuts.keys["split"], "N")
        dlg = ShortcutDialog(w)
        dlg.restore()
        dlg.submit()
        self.assertEqual(w.shortcuts.keys, DEFAULTS)

    def test_failure_and_scope(self):
        (self.root / "shortcuts.json").write_text('{"split":"N"}')
        w = self.window(self.d)
        self.assertTrue(w.shortcuts.warning)
        self.assertEqual(w.shortcuts.keys, DEFAULTS)
        dlg = ShortcutDialog(w)
        dlg.show()
        dlg.search.setText("磁性编辑")
        dlg.change("Ctrl+K")
        w.shortcuts.path = self.root / "missing" / "shortcuts.json"
        dlg.submit()
        self.assertIn("无法保存", dlg.status.text())
        self.assertEqual(w.shortcuts.keys["magnetic"], "G")
        w.shortcuts.path = self.root / "shortcuts.json"
        dlg.submit()
        self.assertIn("Ctrl+K", w.cutMode.itemText(3))
        w.activateWindow()
        QTest.qWait(100)
        w.search.setFocus()
        QTest.keyClick(w.search, Qt.Key_K, Qt.ControlModifier)
        self.assertEqual(w.cutMode.currentIndex(), 0)
        w.line.setFocus()
        QTest.keyClick(w.line, Qt.Key_K, Qt.ControlModifier)
        self.assertEqual(w.cutMode.currentIndex(), 3)

    def test_local_commands(self):
        w = self.window(edit([self.clip], "set", fx=["柔焦"]))
        dlg = ShortcutDialog(w)
        dlg.search.setText("删除效果")
        dlg.change("Ctrl+S")
        self.assertIn("保存", dlg.status.text())
        self.assertFalse(dlg.save.isEnabled())
        dlg.change("Ctrl+K")
        dlg.search.setText("插入节点")
        dlg.change("J")
        dlg.submit()
        w.effectPanel.reveal()
        QTest.qWait(100)
        row = w.effectPanel.rows[0]
        row.toggle.setFocus()
        QTest.keyClick(row.toggle, Qt.Key_Delete)
        self.assertEqual(len(w.effectPanel.rows), 1)
        QTest.keyClick(row.toggle, Qt.Key_K, Qt.ControlModifier)
        self.assertEqual(len(w.effectPanel.rows), 0)
        self.assertEqual(len(w.d), 1)
        points = PointEditor([[0, 0], [300, 500], [200, 700]], keys=w.shortcuts.keys)
        points.show()
        QTest.keyClick(points.plot, Qt.Key_Insert)
        self.assertEqual(len(points.plot.points), 3)
        QTest.keyClick(points.plot, Qt.Key_J)
        self.assertEqual(len(points.plot.points), 4)
        points.close()

    def scene(self, group=False):
        d = [
            dict(self.clip, track=t, start=a, length=b)
            for t, a, b in [
                (0, 0, 30),
                (0, 45, 32),
                (1, 36, 26),
                (2, 20, 28),
                (2, 70, 40),
            ]
        ]
        if group:
            d = edit(d, "batch", indices=[2, 4], action="group")
        w = self.window(d)
        w.seek(15)
        self.line = w.line
        return w

    def point(self, frame, track):
        return QPoint(self.line.x(frame), self.line.y(track) + self.line.row // 2)

    def box(self, a, b, modifiers=Qt.NoModifier, cancel=None):
        line = self.line
        QTest.mousePress(line, Qt.LeftButton, modifiers, a)
        QTest.mouseMove(line, b)
        self.assertIsNotNone(line.marquee)
        if cancel:
            cancel()
        QTest.mouseRelease(line, Qt.LeftButton, modifiers, b)
        self.assertIsNone(line.marquee)
        self.assertIsNone(line.drag)

    def test_multi_track_selection(self):
        w = self.scene()
        l = w.line
        a, b = self.point(32, 0), self.point(65, 2)
        self.box(a, b)
        self.assertEqual(w.selection(), {1, 2, 3})
        self.assertEqual((w.i, w.f), (3, 15))
        self.assertIn("3 段", w.cliptitle.text())
        self.assertFalse(w.undo)
        self.box(self.point(31, 0), self.point(8, 0), Qt.ControlModifier)
        self.assertEqual(w.selection(), {0, 1, 2, 3})
        self.box(self.point(65, 3), self.point(34, 0))
        self.assertEqual(w.selection(), {1, 2, 3})
        self.box(self.point(25, 4), self.point(10, 3))
        self.assertEqual(w.selection(), {1, 2, 3})
        self.assertEqual(w.f, 15)
        QTest.keyClick(l, Qt.Key_Delete)
        self.assertEqual(len(w.d), 2)
        QTest.keyClick(l, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w.selection(), {1, 2, 3})
        QTest.mouseClick(l, Qt.LeftButton, pos=a)
        self.assertEqual(w.f, 32)
        self.assertEqual(len(w.selection()), 1)
        QTest.keyClick(l, Qt.Key_Down, Qt.ShiftModifier)
        self.assertEqual(len(w.selection()), 2)
        QTest.mousePress(l, Qt.LeftButton, pos=QPoint(l.x(12), 15))
        QTest.mouseMove(l, QPoint(l.x(42), 15))
        QTest.mouseRelease(l, Qt.LeftButton, pos=QPoint(l.x(42), 15))
        self.assertEqual(w.f, 42)

    def test_group_lock_cancel(self):
        w = self.scene(True)
        l = w.line
        a, b = self.point(31, 1), self.point(53, 1)
        self.box(a, b, cancel=lambda: QTest.keyClick(l, Qt.Key_Escape))
        self.assertEqual(w.selection(), {0})
        self.box(a, b, cancel=w.search.setFocus)
        self.assertEqual(w.selection(), {0})
        l.setFocus()
        self.box(a, b)
        self.assertEqual(w.selection(), {2, 4})
        l.lockTrack(2)
        self.box(self.point(34, 0), self.point(60, 3))
        self.assertEqual(w.selection(), {1})
        self.assertEqual(w.f, 15)
        self.assertFalse(w.undo)

    def test_empty_marquee_preserves_keys(self):
        w = self.window(self.d)
        self.line = w.line
        w.select_keys([8, 24])
        self.box(self.point(30, 3), self.point(50, 2), Qt.ControlModifier)
        self.assertEqual(w.keySet, {8, 24})
        self.box(self.point(30, 3), self.point(50, 0))
        self.assertFalse(w.keySet)

    def test_hidden_track(self):
        doc = Project(
            [
                dict(self.clip, track=0, length=90),
                dict(self.clip, track=1, start=20, length=40),
            ],
            6,
        )
        w = self.window(doc)
        self.line = w.line
        # Leave four pixels below the last visible row.
        w.line.setFixedHeight(263)
        QTest.qWait(100)
        w.vertical.setValue(1)
        bottom = w.line.height() - 1
        self.assertIsNone(w.line.hit(QPoint(w.line.x(10), bottom))[0])
        self.box(self.point(9, 1), QPoint(w.line.x(48), bottom))
        self.assertEqual(w.selection(), {1})


if __name__ == "__main__":
    unittest.main()

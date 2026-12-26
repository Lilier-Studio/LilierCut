"""Right-hand editors on real Qt widgets and synthetic FFmpeg media."""

import subprocess
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QImage, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDockWidget

import core
import effects
import transitions
from bench_seek import wait
from test_v031 import EditorFixture
from test_workspace import capture, check_values, hover
from transition_gallery import ORDER


class Precision(EditorFixture, unittest.TestCase):
    def test_inline_keys(self):
        w = self.window(self.d)
        dock = w.findChild(QDockWidget, "属性")
        w.seek(24)
        line = w.line
        wait(lambda: w.currentKey in w.ram and w.view.img is not None)
        scale = w.keyButtons["scale"]
        self.assertTrue(scale.property("marked"))
        self.assertIn("移除缩放", scale.accessibleName())
        self.assertEqual(
            set(w.keyButtons), {"motion", "scale", "angle", "opacity", "gain"}
        )
        for size in ((1366, 768), (1920, 1080), (2560, 1440)):
            w.setFixedSize(*size)
            QTest.qWait(80)
            check_values(w)
            capture(w, f"inline-{size[0]}-{w.devicePixelRatio()}")
        w.setFixedSize(1366, 768)
        dock.setFloating(True)
        dock.resize(282, 432)
        dock.activateWindow()
        QTest.qWait(80)
        check_values(w)
        capture(dock, f"inline-floating-{w.devicePixelRatio()}")
        for key in ("motion", "angle", "opacity", "gain"):
            control = w.keyButtons[key]
            self.assertFalse(control.property("marked"))
            control.setFocus()
            QTest.keyClick(control, Qt.Key_Space)
            self.assertEqual(w.keyChannel, key)
            self.assertEqual(core.keyframes(w.d[0], key), [24])
            self.assertTrue(control.property("marked"))
            self.assertFalse(w.playing)
            QTest.mouseClick(control, Qt.LeftButton)
            self.assertFalse(core.keyframes(w.d[0], key))
        dock.setFloating(False)
        w.restoreState(w.defaultLayout)
        w.activateWindow()
        w.seek(32)
        QTest.qWait(100)
        self.assertFalse(scale.property("marked"))
        hover(scale)
        capture(dock, "inline-hover")
        QTest.mousePress(scale, Qt.LeftButton)
        capture(dock, "inline-press")
        QTest.mouseRelease(scale, Qt.LeftButton, pos=QPoint(-10, -10))
        self.assertNotIn(32, core.keyframes(w.d[0], "scale"))
        line.lockTrack(0)
        self.assertFalse(any(b.isEnabled() for b in w.keyButtons.values()))
        capture(dock, "inline-locked")
        line.lockTrack(0)
        w.replace([], None, [])
        self.assertFalse(w.moveKey.isEnabled())
        self.assertFalse(w.interval.isEnabled())
        capture(w, "inline-empty")

    def test_key_menu_target(self):
        w = self.window(self.d)
        line = w.line
        w.seek(61)
        w.choose_channel("motion")
        point = QPoint(line.x(24), line.bounds(w.d[0]).bottom() - 9)
        seen = []

        def select_mode():
            menu = QApplication.activePopupWidget()
            if not menu:
                return
            try:
                capture(menu, "inline-key-menu")
                seen.extend(a.text() for a in menu.actions())
                for action in menu.actions():
                    if action.text() == "到下一点的插值":
                        modes = action.menu()
                        modes.popup(
                            menu.mapToGlobal(menu.actionGeometry(action).topRight())
                        )
                        capture(modes, "inline-segment-menu")
                        hold = next(a for a in modes.actions() if a.text() == "保持")
                        QTest.mouseClick(
                            modes,
                            Qt.LeftButton,
                            pos=modes.actionGeometry(hold).center(),
                        )
                        break
            finally:
                menu.close()

        QTimer.singleShot(100, select_mode)
        QTest.mouseClick(line, Qt.RightButton, pos=point)
        self.assertIn("移动到帧…", seen)
        self.assertIn("删除关键帧", seen)
        self.assertNotIn("删除", seen)
        self.assertEqual((w.f, w.keyChannel), (24, "scale"))
        self.assertEqual(w.d[0]["intervals"]["scale"], {"8": [35, 60], "24": "hold"})
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, self.d)
        seen.clear()

        def inspect():
            menu = QApplication.activePopupWidget()
            if menu:
                seen.extend(a.text() for a in menu.actions())
                menu.close()

        QTimer.singleShot(90, inspect)
        QTest.keyClick(line, Qt.Key_F10, Qt.ShiftModifier)
        self.assertIn("删除关键帧", seen)
        line.lockTrack(0)
        seen.clear()
        QTimer.singleShot(90, inspect)
        QTest.mouseClick(line, Qt.RightButton, pos=point)
        self.assertIn("轨道已锁定", seen)
        self.assertNotIn("删除关键帧", seen)
        self.assertEqual(w.d, self.d)

    def test_same_frame_menu(self):
        doc = core.edit(self.d, "key", channel="angle", frame=24, value=45)
        doc = core.edit(doc, "key", channel="angle", frame=25, value=90)
        w = self.window(doc)
        w.z = 3
        w.refresh()
        line = w.line
        point = QPoint(line.x(24), line.bounds(w.d[0]).bottom() - 9)
        self.assertEqual(line.markerAt(doc[0], point + QPoint(3, 0)), 25)
        w.choose_channel("scale")
        w.seek(24)
        w.select_keys([8, 46])

        def choose_rotation():
            menu = QApplication.activePopupWidget()
            if menu:
                for a in menu.actions():
                    if a.text() == "同帧属性":
                        for channel in a.menu().actions():
                            if channel.text() == "旋转":
                                channel.trigger()
                menu.close()

        QTimer.singleShot(80, choose_rotation)
        QTest.mouseClick(line, Qt.RightButton, pos=point)
        self.assertEqual(w.keyChannel, "angle")
        self.assertFalse(w.keySet)

        def delete_point():
            menu = QApplication.activePopupWidget()
            if menu:
                for cmd in menu.actions():
                    if cmd.text() == "删除关键帧":
                        cmd.trigger()
                        break
                menu.close()

        QTimer.singleShot(80, delete_point)
        QTest.mouseClick(line, Qt.RightButton, pos=point)
        self.assertEqual(core.keyframes(w.d[0], "angle"), [25])
        self.assertIn(24, core.keyframes(w.d[0], "scale"))
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, doc)

    def test_monitor_draft(self):
        doc = [dict(self.clip, start=i * 40, length=40, src=i * 30) for i in range(3)]
        w = self.window(doc)
        w.seek(11)
        w.selectAllClips()
        p = w.transitionPanel
        w.transitionAction.trigger()
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertTrue(p.bar.isVisible())
        self.assertFalse(w.transportBar.isVisible())
        p.tiles["iris"].click()
        wait(lambda: w.view.transitionImage is not None)
        self.assertEqual(p.plan[0][transitions.OUT]["kind"], "iris")
        frame = p.slider.value()
        QTest.keyClick(p.slider, Qt.Key_Right)
        self.assertEqual(p.slider.value(), frame + 1)
        self.assertEqual(w.f, 11)
        p.cut.setCurrentIndex(1)
        wait(lambda: p.time.text() != "合成中…")
        self.assertGreater(p.slider.value(), 60)
        self.assertIn("00:00:02:20", p.status.text())
        wait(lambda: all(p.tiles[k].frames for k in ORDER))
        capture(w, f"inline-transition-{w.devicePixelRatio()}")
        p.frames.setValue(120)
        self.assertFalse(p.applyBtn.isEnabled())
        self.assertFalse(p.active)
        self.assertIsNone(w.view.transitionImage)
        p.frames.setValue(15)
        p.preview.click()
        wait(lambda: p.loopTimer.isActive())
        w.seek(15)
        self.assertFalse(p.active)
        self.assertFalse(p.loopTimer.isActive())
        self.assertTrue(w.transportBar.isVisible())
        with patch("transition_ui.core.command", side_effect=ValueError):
            p.preview.click()
            self.assertFalse(p.active)
            self.assertIn("失败", p.status.text())
        p.preview.click()
        wait(lambda: p.loopTimer.isActive())
        p.dock.close()
        self.assertFalse(p.active)
        self.assertFalse(w.undo)
        self.assertEqual(w.d, doc)

    def test_transition_gallery_recovery_and_batch(self):
        doc = [dict(self.clip, start=i * 40, length=40) for i in range(24)]
        doc = core.edit(doc, "transition", indices=list(range(12)), kind="diamond")
        w = self.window(doc)
        p = w.transitionPanel
        w.selectAllClips()
        with patch("transition_gallery.thumbnail_args", side_effect=ValueError):
            p.dock.raise_()
            wait(lambda: p.kind.failed)
        self.assertTrue(p.retry.isVisible())
        p.retry.click()
        wait(lambda: all(p.tiles[k].frames for k in ORDER))
        p.dock.setFloating(True)
        p.dock.resize(282, 295)
        QTest.qWait(100)
        tile = p.tiles["diamond"]
        viewport = p.scroll.viewport()
        self.assertTrue(
            viewport.rect().contains(tile.mapTo(viewport, tile.rect().bottomRight()))
        )
        self.assertLessEqual(p.minimumSizeHint().width(), 282)
        self.assertFalse(p.replace.isChecked())
        p.tiles["tiles"].click()
        p.replace.click()
        self.assertIn("23", p.applyBtn.text())
        p.applyBtn.click()
        self.assertTrue(all(c[transitions.OUT]["kind"] == "tiles" for c in w.d[:-1]))
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, doc)

    def test_transition_gallery(self):
        w = self.window([])
        p = w.transitionPanel
        p.dock.raise_()
        self.assertCountEqual(ORDER, transitions.KINDS)
        wait(lambda: all(p.tiles[k].frames for k in ORDER))
        self.assertFalse(p.applyBtn.isEnabled())
        self.assertFalse(p.preview.isEnabled())
        self.assertEqual(p.scroll.horizontalScrollBar().maximum(), 0)
        for k in ORDER:
            tile = p.tiles[k]
            self.assertFalse(tile.icon().isNull(), k)
            self.assertNotEqual(
                tile.frames[0].pixmap(64, 36).toImage(),
                tile.frames[-1].pixmap(64, 36).toImage(),
            )
        tile = p.tiles["zoom_in"]
        hover(p.status)
        hover(tile)
        wait(lambda: tile.timer.isActive())
        wait(lambda: tile.icon().cacheKey() != tile.poster.cacheKey())
        hover(p.status)
        self.assertFalse(tile.timer.isActive())
        self.assertEqual(tile.icon().cacheKey(), tile.poster.cacheKey())
        self.assertEqual(p.kind.currentData(), "dissolve")
        tile.setFocus()
        QTest.keyClick(tile, Qt.Key_Right)
        target = p.tiles["zoom_out"]
        self.assertTrue(target.hasFocus())
        self.assertEqual(p.kind.currentData(), "dissolve")
        QTest.keyClick(target, Qt.Key_Space)
        self.assertEqual(p.kind.currentData(), "zoom_out")
        self.assertFalse(w.playing)
        doc = [dict(self.clip, start=i * 40, length=40) for i in range(2)]
        w.replace(doc, None, doc)
        w.selectAllClips()
        p.dock.raise_()
        self.assertEqual(p.kind.currentData(), "zoom_out")
        start = w.f
        p.preview.click()
        self.assertIsNone(QApplication.activeModalWidget())
        wait(lambda: p.loopTimer.isActive())
        self.assertIsNotNone(w.view.transitionImage)
        QTest.keyClick(p.slider, Qt.Key_Escape)
        self.assertFalse(p.active)
        self.assertIsNone(w.view.transitionImage)
        self.assertEqual(w.d, doc)
        self.assertEqual(w.f, start)
        self.assertFalse(w.undo)
        p.applyBtn.click()
        self.assertEqual(w.d[0][transitions.OUT]["kind"], "zoom_out")
        self.assertEqual(len(w.undo), 1)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, doc)
        p.dock.close()
        self.assertNotIn("txThumbs", w.jobs)

    def test_nudge(self):
        w = self.window([self.clip])
        w.seek(20)
        for name in ("x", "y", "angle", "scale", "opacity", "gain"):
            with self.subTest(name=name):
                field = w.fields[name]
                start = field.value()
                field.setFocus()
                for key, expected in [
                    (Qt.Key_Left, -1),
                    (Qt.Key_Right, 0),
                    (Qt.Key_Down, -1),
                    (Qt.Key_Up, 0),
                ]:
                    QTest.keyClick(field, key)
                    self.assertEqual(w.d[0][name], start + expected)
                    self.assertEqual(w.f, 20)
                QTest.keyClick(field, Qt.Key_Left, Qt.ShiftModifier)
                self.assertEqual(w.d[0][name], start - 10)
                self.assertEqual(field.buttonSymbols(), field.ButtonSymbols.NoButtons)
                w.line.setFocus()
                pos = field.rect().center()
                for delta in (60, 60):
                    event = QWheelEvent(
                        QPointF(pos),
                        QPointF(field.mapToGlobal(pos)),
                        QPoint(),
                        QPoint(0, delta),
                        Qt.NoButton,
                        Qt.NoModifier,
                        Qt.NoScrollPhase,
                        False,
                    )
                    QApplication.sendEvent(field, event)
                self.assertEqual(w.d[0][name], start - 9)
                self.assertEqual(w.f, 20)
                self.assertTrue(field.hasFocus())
                field.selectAll()
                QTest.keyClicks(field, "17")
                QTest.keyClick(field, Qt.Key_Escape)
                self.assertEqual(field.value(), start - 9)
        w.line.lockTrack(0)
        self.assertFalse(w.fields["scale"].isEnabled())
        self.assertFalse(w.fields["opacity"].slider.isEnabled())
        self.assertFalse(w.gradePanel.wheel.isEnabled())

    def test_color(self):
        w = self.window([self.clip])
        w.seek(25)
        panel = w.gradePanel
        panel.dock.raise_()
        wheel = panel.wheel
        QTest.qWait(70)
        original = w.d
        for cancel in (True, False):
            QTest.mousePress(wheel, Qt.LeftButton, pos=QPoint(74, 42))
            QTest.mouseMove(wheel, QPoint(42, 42))
            if cancel:
                QTest.keyClick(wheel, Qt.Key_Escape)
            QTest.mouseRelease(wheel, Qt.LeftButton, pos=QPoint(74, 26))
            if cancel:
                self.assertEqual(w.d, original)
                self.assertFalse(w.undo)
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.fields["hue"].value(), 90)
        self.assertEqual(w.fields["saturation"].value(), 150)
        self.assertEqual(w.f, 25)
        QTest.keyClick(wheel, Qt.Key_Left)
        self.assertEqual(w.d[0]["hue"], 89)
        panel.keys["hue"].click()
        w.fields["hue"].setValue(30)
        w.seek(35)
        w.apply("color_wheel", hue=62, saturation=125, frame=35)
        self.assertEqual(core.keyframes(w.d[0], "hue"), [25, 35])
        self.assertEqual(w.d[0]["saturation"], 125)
        w.seek(25)
        self.assertEqual(wheel.hue, 30)
        w.resetColor.click()
        self.assertEqual((wheel.hue, wheel.saturation), (0, 100))
        w.history(w.undo, w.redo)
        self.assertEqual(wheel.hue, 30)

    def test_effect_editors(self):
        w = self.window([self.clip])
        self.assertTrue(w.effectPanel.dock.isHidden())
        w.visuals.reveal()
        for spec in effects.BUILTINS:
            w.visuals.search.setText(spec.id)
            tiles = w.visuals.tiles
            self.assertEqual(tiles.count(), 1)
            QTest.mouseClick(
                tiles.viewport(),
                Qt.LeftButton,
                pos=tiles.visualItemRect(tiles.item(0)).center(),
            )
            QTest.qWait(30)
            row = w.effectPanel.rows[-1]
            field = row.fields[0]
            p = spec.parameters[0]
            self.assertEqual(field.field.value(), p.default)
            field.slider.setValue(p.default - 1)
            self.assertEqual(
                effects.instances(w.d[0])[-1]["params"], {p.key: p.default - 1}
            )
            field.reset.click()
            self.assertEqual(field.slider.value(), p.default)
            w.history(w.undo, w.redo)
            self.assertEqual(field.field.value(), p.default - 1)
            row.toggle.click()
            self.assertFalse(field.slider.isEnabled())
            row.toggle.click()
            self.assertTrue(field.slider.isEnabled())
        self.assertEqual(len(w.effectPanel.rows), 4)
        w.fields["scale"].setValue(67)
        w.fields["hue"].setValue(73)
        before = effects.instances(w.d[0])
        w.resetBtn.click()
        self.assertEqual(w.d[0]["scale"], 100)
        self.assertEqual(w.d[0]["hue"], 73)
        self.assertEqual(effects.instances(w.d[0]), before)
        self.assertEqual(core.unpack(core.pack(w.d)), w.d)
        w.effectPanel.append("ffmpeg.negate")
        w.effectPanel.rows[-1].fields[0].field.setValue(36)
        self.assertEqual(w.d[0]["fx"][0]["params"], {"mix": 99})
        self.assertEqual(w.d[0]["fx"][-1]["params"], {"mix": 36})

    def test_docks_and_transition(self):
        w = self.window([])
        right = w.findChild(QDockWidget, "属性")
        docks = [w.effectPanel.dock, w.gradePanel.dock, w.transitionPanel.dock]
        self.assertTrue(docks[0].isHidden())
        self.assertEqual(set(w.tabifiedDockWidgets(right)), set(docks[1:]) | {w.rail.dock})
        w.replace([self.clip], None, [self.clip])
        w.visuals.put("ffmpeg.mono")
        self.assertEqual(set(w.tabifiedDockWidgets(right)), set(docks) | {w.rail.dock})
        for dock in docks:
            dock.raise_()
            dock.setFloating(True)
            dock.resize(282, 295)
            QTest.qWait(25)
            self.assertTrue(dock.isFloating())
            self.assertEqual(dock.widget().scroll.horizontalScrollBar().maximum(), 0)
            dock.close()
            w.resetLayout()
        docks[1].setFloating(True)
        docks[1].move(-50000, -50000)
        w.recoverFloatingPanels()
        self.assertTrue(
            any(
                screen.availableGeometry().intersects(docks[1].frameGeometry())
                for screen in QApplication.screens()
            )
        )
        docks[1].setFloating(False)
        w.restoreState(w.defaultLayout)
        panel = w.transitionPanel
        self.assertFalse(panel.applyBtn.isEnabled())
        doc = [dict(self.clip, start=i * 25, length=25) for i in range(2)]
        w.replace(doc, None, doc)
        w.selectAllClips()
        panel.dock.raise_()
        panel.frames.setValue(120)
        self.assertFalse(panel.applyBtn.isEnabled())
        panel.kind.setCurrentIndex(2)
        panel.frames.setValue(15)
        QTest.keyClick(panel.frames, Qt.Key_Left)
        panel.preview.click()
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertTrue(panel.active)
        panel.stop_preview()
        self.assertEqual(w.d, doc)
        panel.applyBtn.click()
        self.assertEqual(w.d[0][transitions.OUT]["frames"], 14)
        self.assertFalse(panel.applyBtn.isEnabled())
        panel.remove.click()
        self.assertEqual(w.d, doc)
        w.history(w.undo, w.redo)
        self.assertIn(transitions.OUT, w.d[0])

    def test_transition_strip_edit_and_remove(self):
        # The outgoing clip need not come first in document order.
        clips = [dict(self.clip, start=i * 60, length=60) for i in (1, 0, 2)]
        doc = core.edit(
            clips,
            "transition",
            indices=[1, 0],
            kind="push_up",
            frames=15,
            ease="smooth",
            inside=False,
        )
        w = self.window(doc)
        line, panel = w.line, w.transitionPanel
        panel.dock.close()
        w.z = 2
        w.seek(60)
        w.refresh()
        QTest.qWait(60)
        pt = QPoint(line.x(60), line.bounds(doc[0]).top() + 10)
        hover(line, pt + QPoint(40, 0))
        QTest.qWait(70)
        hover(line, pt)
        QTest.qWait(40)
        self.assertIn("向上推移", line.toolTip())
        QTest.mousePress(line, Qt.LeftButton, pos=pt)
        self.assertIsNone(line.drag)
        QTest.mouseMove(line, pt + QPoint(20, 0))
        QTest.mouseRelease(line, Qt.LeftButton, pos=pt + QPoint(20, 0))
        QTest.qWait(50)
        self.assertTrue(panel.dock.isVisible())
        self.assertEqual(w.selection(), {0, 1})
        self.assertEqual(w.f, 60)
        self.assertFalse(w.undo)
        self.assertEqual(panel.kind.currentData(), "push_up")
        self.assertEqual(panel.ease.currentData(), "smooth")
        self.assertFalse(panel.inside.isChecked())
        self.assertFalse(panel.applyBtn.isEnabled())
        self.assertIn("向上推移", line.accessibleDescription())
        panel.frames.setValue(17)
        panel.kind.setCurrentIndex(panel.kind.findData("iris"))
        QTest.mouseDClick(line, Qt.LeftButton, pos=pt)
        QTest.mouseRelease(line, Qt.LeftButton, pos=pt)
        self.assertIsNone(QApplication.activeModalWidget())
        wait(lambda: panel.loopTimer.isActive())
        self.assertEqual(panel.options()["frames"], 17)
        QTest.keyClick(line, Qt.Key_Escape)
        self.assertFalse(panel.active)
        self.assertEqual(w.d, doc)
        QTest.mouseClick(panel.applyBtn, Qt.LeftButton)
        self.assertEqual(w.d[1][transitions.OUT]["frames"], 17)
        self.assertEqual(w.d[1][transitions.OUT]["kind"], "iris")
        self.assertEqual(len(w.undo), 1)
        line.setFocus()
        QTest.qWait(50)
        QTest.keyClick(line, Qt.Key_Delete)
        self.assertEqual(w.d, clips)
        w.history(w.undo, w.redo)
        self.assertEqual(w.editBtns[2].text(), "移除转场")
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, doc)
        self.assertEqual(w.f, 60)
        QTest.keyClick(line, Qt.Key_Escape)
        self.assertFalse(w.activeTransition)
        self.assertEqual(w.editBtns[2].text(), "删除")

    def test_transition_strip_targets(self):
        clips = [dict(self.clip, start=i * 40, length=40) for i in range(3)]
        doc = core.edit(
            clips,
            "transition",
            indices=[0, 1, 2],
            kind="doors",
            frames=3,
        )
        w = self.window(doc)
        line, panel = w.line, w.transitionPanel
        w.z = 0.4
        w.refresh()
        y = line.bounds(doc[0]).top() + 9
        pt = QPoint(line.x(80) - 5, y)
        QTest.mouseClick(line, Qt.LeftButton, pos=pt)
        self.assertEqual(w.selection(), {1, 2})
        self.assertEqual(line.transition_at(QPoint(line.x(40) + 6, y)), (0, 1))
        line.lockTrack(0)
        QTest.mouseClick(line, Qt.LeftButton, pos=pt)
        self.assertIn("锁定", panel.status.text())
        self.assertEqual(panel.frames.value(), 3)
        self.assertFalse(panel.remove.isEnabled())
        self.assertFalse(w.editBtns[2].isEnabled())
        line.lockTrack(0)
        actions = []

        def inspect():
            popup = QApplication.activePopupWidget()
            if popup:
                actions.extend(popup.actions())
                popup.close()

        QTimer.singleShot(100, inspect)
        QTest.mouseClick(line, Qt.RightButton, pos=pt)
        self.assertEqual(actions, [w.transitionAction, w.editBtns[2]])
        w.z = 3
        w.refresh()
        edge = QPoint(line.x(80), line.bounds(doc[2]).bottom() - 3)
        QTest.mousePress(line, Qt.LeftButton, pos=edge)
        self.assertEqual(line.drag[0], "left")
        self.assertFalse(w.activeTransition)
        QTest.keyClick(line, Qt.Key_Escape)
        QTest.mouseRelease(line, Qt.LeftButton, pos=edge)
        self.assertEqual(w.d, doc)
        self.assertFalse(w.undo)

    def test_parameter_pixels(self):
        doc = [dict(self.clip, length=3)]

        def still(d):
            image = QImage.fromData(
                subprocess.check_output(core.command(d, "-", 720, 0, 1))
            )
            self.assertFalse(image.isNull())
            return image

        original = still(doc)
        mixed = doc
        for spec, value in zip(effects.BUILTINS, [50, 35, 12, 23]):
            p = spec.parameters[0]
            default = core.edit(doc, "effect_add", type_id=spec.id)

            def change(d, v, key=p.key):
                return core.edit(
                    d, "effect_param", instance=d[0]["fx"][-1]["id"], key=key, value=v
                )

            with self.assertRaises(ValueError):
                change(default, p.maximum + 1)
            sample = still(change(default, value))
            self.assertNotEqual(sample, still(default))
            self.assertNotEqual(sample, original)
            if spec.id == "ffmpeg.negate":
                pixel = sample.pixelColor(44, 21)
                self.assertTrue(all(abs(c - 127) <= 4 for c in pixel.getRgb()[:3]))
            if p.minimum == 0:
                self.assertEqual(still(change(default, 0)), original)
            mixed = change(core.edit(mixed, "effect_add", type_id=spec.id), value)
        mixed = core.edit(mixed, "color_wheel", frame=0, hue=38, saturation=125)
        reference = still(mixed)
        out = self.root / "precision.mp4"
        subprocess.run(core.export_args(mixed, out, 720), check=True)
        result = QImage.fromData(
            subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(out),
                    "-frames:v",
                    "1",
                    "-c:v",
                    "png",
                    "-f",
                    "image2pipe",
                    "-",
                ]
            )
        )
        self.assertEqual(result.size(), reference.size())
        diff = [
            abs(c - d)
            for x in range(8, reference.width(), 17)
            for y in range(6, reference.height(), 11)
            for c, d in zip(
                result.pixelColor(x, y).getRgb()[:3],
                reference.pixelColor(x, y).getRgb()[:3],
            )
        ]
        self.assertLess(sum(diff) / len(diff), 6)


if __name__ == "__main__":
    unittest.main()

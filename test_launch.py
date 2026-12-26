"""Native splash and read-only artwork viewer in an isolated workspace."""

import os
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDockWidget, QLabel, QPushButton, QSlider

import launch_ui as ui
from bench_seek import wait
from test_v031 import EditorFixture
from test_workspace import capture, hover


class Launch(EditorFixture, unittest.TestCase):
    def scene(self):
        w = self.window([])
        w.setFixedSize(*map(int, os.getenv("STUDIO_SIZE", "1366x768").split("x")))
        w.activateWindow()
        QTest.qWait(120)
        return w

    def shot(self, w, widget, stage):
        QTest.qWait(90)
        capture(widget, f"art-{w.width()}-{w.devicePixelRatio()}-{stage}")

    def dialog(self, w):
        w.artworkAction.trigger()
        wait(
            lambda: isinstance(QApplication.activeModalWidget(), ui.ArtworkDialog), 2000
        )
        return QApplication.activeModalWidget()

    def test_cover(self):
        w = self.scene()
        w.settings.remove("startup")
        splash = ui.start()
        try:
            self.assertTrue(splash.isVisible())
            self.assertEqual(splash.size().width(), ui.W)
            self.shot(w, splash, "start")
            splash.stage("正在创建工作区…")
            QTest.keyClick(splash, Qt.Key_Escape)
            self.assertFalse(splash.isVisible())
            splash.stage("正在创建工作区…")
            self.assertFalse(splash.isVisible())
        finally:
            splash.close()
        self.shot(w, w, "empty")
        self.assertTrue(w.view.button.isVisible())
        self.assertFalse(w.exportBtn.isEnabled())
        self.assertIn("导入", w.statusBar().currentMessage())
        w.replace([self.clip], None, [self.clip])
        w.fit()
        w.seek(64)
        wait(lambda: w.currentKey in w.ram)
        self.assertIn("裁剪", w.statusBar().currentMessage())
        self.assertFalse(w.view.button.isVisible())
        self.shot(w, w, "edit")
        dock = w.findChild(QDockWidget, "属性")
        dock.setFloating(True)
        dock.resize(282, 408)
        dock.move(-20000, -20000)
        w.recoverFloatingPanels()
        QTest.qWait(75)
        self.assertTrue(w.screen().availableGeometry().intersects(dock.frameGeometry()))
        self.shot(w, dock, "float")
        dock.setFloating(False)
        w.restoreState(w.defaultLayout)
        self.assertFalse(dock.isFloating())

    def test_gallery(self):
        w = self.scene()
        old = self.root / "old.png"
        custom = QImage(64, 64, QImage.Format_RGB32)
        custom.fill(QColor("#ff00ff"))
        self.assertTrue(custom.save(str(old)))
        w.settings.setValue("startup/image", str(old))
        w.settings.setValue("startup/focus", 75)
        splash = ui.start()
        self.addCleanup(splash.close)
        self.assertTrue(splash.mark.isNull())
        self.assertNotIn(ui.COMPANY, splash.accessibleName())
        self.assertNotEqual(splash.back.pixelColor(1200, 400), QColor("#ff00ff"))
        self.assertIn("正在载入", splash.accessibleDescription())
        QTest.mouseClick(splash, Qt.LeftButton)
        self.assertFalse(splash.isVisible())
        self.assertEqual(w.artworkAction.text(), "启动画面鉴赏…")
        dlg = self.dialog(w)
        self.shot(w, dlg, "gallery")
        self.assertEqual(dlg.cover.back, splash.back)
        self.assertFalse(dlg.cover.mark.isNull())
        portrait = QImage(str(ui.ASSETS / "portrait.jpg"))
        self.assertEqual((portrait.width(), portrait.height()), (2048, 2048))
        self.assertEqual(
            dlg.cover.back.copy(2 * ui.SPLIT, 0, 2 * ui.H, 2 * ui.H),
            portrait.scaled(
                2 * ui.H, 2 * ui.H, Qt.KeepAspectRatio, Qt.SmoothTransformation
            ),
        )
        self.assertIn(ui.COMPANY, dlg.cover.accessibleName())
        self.assertFalse(dlg.cover.status)
        self.assertEqual(
            [x.text() for x in dlg.findChildren(QLabel)], ["作者：利莉尔Lilier"]
        )
        self.assertFalse(dlg.findChildren(QSlider))
        (close,) = dlg.findChildren(QPushButton)
        self.assertEqual(close.text(), "关闭")
        self.assertIs(dlg.focusWidget(), close)
        QTest.keyClick(close, Qt.Key_Tab)
        self.assertIs(dlg.focusWidget(), close)
        hover(close)
        self.shot(w, dlg, "hover")
        QTest.mousePress(close, Qt.LeftButton)
        self.shot(w, dlg, "press")
        QTest.mouseRelease(close, Qt.LeftButton)
        wait(lambda: QApplication.activeModalWidget() is None)
        self.assertFalse(w.changed())
        self.assertFalse(w.undo)
        w.replace([self.clip], None, [self.clip])
        w.seek(64)
        wait(lambda: w.currentKey in w.ram)
        for key in (Qt.Key_Escape, Qt.Key_Return):
            w.line.setFocus()
            dlg = self.dialog(w)
            QTest.keyClick(dlg, key)
            wait(lambda: QApplication.activeModalWidget() is None)
            self.assertIs(w.focusWidget(), w.line)
            self.assertEqual(w.f, 64)
        self.assertEqual(w.settings.value("startup/image"), str(old))
        self.assertEqual(w.settings.value("startup/focus"), 75)
        self.assertFalse(w.changed())
        self.assertFalse(w.undo)

    def test_missing_assets(self):
        w = self.scene()
        ui.surface.cache_clear()
        self.addCleanup(ui.surface.cache_clear)
        with patch.object(ui, "ASSETS", self.root):
            (self.root / "portrait.jpg").write_bytes(b"invalid")
            dlg = self.dialog(w)
            self.assertFalse(dlg.cover.mark.isNull())
            self.assertIn("GPL-3.0-only", dlg.cover.accessibleName())
            self.assertIn("源码来自利莉尔文化传媒", dlg.cover.accessibleName())
            self.assertTrue(
                any(
                    dlg.cover.mark.pixelColor(x, y).alpha() > 128
                    for x in range(0, 220, 5)
                    for y in range(0, 96, 5)
                )
            )
            self.assertIn(ui.COMPANY, dlg.cover.accessibleName())
            self.assertEqual(
                dlg.cover.back.pixelColor(1200, 400),
                ui.stage_art(ui.H * 2).pixelColor(1200 - 2 * ui.SPLIT, 400),
            )
            self.shot(w, dlg, "fallback")
            QTest.keyClick(dlg, Qt.Key_Escape)
            wait(lambda: QApplication.activeModalWidget() is None)
            with patch.object(ui, "CREDIT_ICON", self.root / "missing.svg"):
                dlg = self.dialog(w)
                self.assertTrue(dlg.cover.mark.isNull())
                self.assertIn(ui.COMPANY, dlg.cover.accessibleName())
                QTest.keyClick(dlg, Qt.Key_Escape)
                wait(lambda: QApplication.activeModalWidget() is None)


if __name__ == "__main__":
    unittest.main()

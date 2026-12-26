"""Exercise workspace interactions against an isolated native Editor."""

import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDockWidget, QMenuBar, QToolButton, QWidget

import theme
from app import Editor
from timeline import EDGE, tc


def hover(widget, pos=None):
    """Use native Qt window hit-testing even if another desktop app covers the editor."""
    top = widget.window()
    if pos is None:
        pos = widget.rect().center()
    QTest.mouseMove(top.windowHandle(), widget.mapTo(top, pos))


def capture(widget, name):
    if os.environ.get("LILIER_UI_SHOTS"):
        folder = Path(".lab/ui-review")
        folder.mkdir(exist_ok=True, parents=True)
        assert widget.grab().save(str(folder / (name + ".png")))


def check_palette(w):
    """Verify the actual Qt surfaces, including the toolbar spacer backgrounds."""
    assert (theme.SKY, theme.INK, theme.ICE) == ("#98C6E4", "#4B5B7D", "#D9E8F2")
    assert "@" not in theme.STYLE
    assert theme.BAR == "#121315" and theme.PANEL == "#191A1D"
    menu = w.findChild(QMenuBar)
    assert all(menu.rect().contains(menu.actionGeometry(a)) for a in menu.actions())
    assert not any(b.isVisible() for b in menu.findChildren(QToolButton))
    assert w.clock.font().families()[0] == theme.MONO[0]
    assert w.search.font().families()[0] == theme.BODY[0]
    assert "双击" not in w.assetCount.text()
    assert (
        w.name.isVisible()
        and w.name.width() > w.name.fontMetrics().horizontalAdvance(w.name.text())
    )
    menu_bar = w.menuWidget()
    assert w.name.geometry().contains(menu_bar.rect().center())
    for surface, layer, minimum in [
        (menu_bar, "main", 0.55),
        (w.clock.parentWidget(), "transport", 0.45),
        (w.findChild(QDockWidget, "属性").titleBarWidget(), "header", 0.5),
        (w.inspector.parentWidget(), "inspector", 0.5),
        (w.findChild(QDockWidget, "素材").widget(), "library", 0.5),
    ]:
        actual = surface.grab().toImage().convertToFormat(QImage.Format_RGB32)
        expected = QImage(actual.size(), QImage.Format_RGB32)
        expected.setDevicePixelRatio(actual.devicePixelRatio())
        with QPainter(expected) as painter:
            theme.frost(painter, surface.rect(), layer)
        # Check both the material and its coverage underneath real child widgets.
        pixels = actual.constBits().cast("I")
        reference = expected.constBits().cast("I")
        samples = range(0, len(pixels), 13)
        matches = [pixels[i] & 255 for i in samples if pixels[i] == reference[i]]
        assert len(matches) >= len(samples) * minimum, (
            layer,
            len(matches),
            len(samples),
        )
        assert max(matches) - min(matches) >= 12, layer
        for spacer in surface.findChildren(QWidget, "spacer"):
            if spacer.width() > 4 and spacer.isVisible():
                pos = (
                    spacer.mapTo(surface, spacer.rect().center())
                    * actual.devicePixelRatio()
                )
                assert actual.pixel(pos) == expected.pixel(pos)
    assert theme._frost_material.cache_info().misses == 1


def check_values(w):
    """Both columns should show signed extremes without scrolling over the unit."""
    for name, unit in [
        ("x", "px"),
        ("y", "px"),
        ("angle", "°"),
        ("scale", "%"),
        ("start", "帧"),
        ("src", "帧"),
        ("length", "帧"),
    ]:
        field = w.fields[name]
        assert field.property("unit") == unit and unit in field.accessibleDescription()
        editor = field.lineEdit()
        widest = max(
            editor.fontMetrics().horizontalAdvance(str(v))
            for v in (field.minimum(), field.maximum())
        )
        assert editor.width() >= widest + 3, (name, widest, editor.width())
        if name in ("x", "y", "scale", "angle"):
            assert editor.width() - editor.textMargins().right() >= widest + 3, (
                name,
                widest,
                editor.width(),
            )
        else:
            assert editor.geometry().right() < field.width() - 18
    assert w.speed.width() == w.fields["src"].width()
    assert w.fields["scale"].height() == 24
    assert w.propScroll.horizontalScrollBar().maximum() == 0


def exercise(w, root):
    w.resize(1366, 768)
    w.show()
    w.activateWindow()
    QTest.qWait(150)
    assert not w.playBtn.isEnabled() and not w.exportBtn.isEnabled()
    assert w.inspector.currentIndex() == 0
    check_palette(w)
    w.path = Path(root) / ("長い工程名称" * 24 + ".lilier")
    w.refresh()
    QTest.qWait(60)
    assert w.name.toolTip() == str(w.path) and "…" in w.name.text()
    assert w.menuWidget().widgetForAction(w.exportBtn).width() >= 60
    capture(w.menuWidget(), "glass-title")
    w.path = None
    w.refresh()
    img = QImage(320, 180, QImage.Format_RGB32)
    img.fill(0xFF4B5B7D)
    src = root / "長い名前のクリップ_海边的列车_用于测试极长中文名称的剪辑片段.png"
    assert img.save(str(src))
    assert w.add(str(src))
    assert w.inspector.currentIndex() == 1 and w.bin.count() == 1
    assert "双击" in w.assetCount.text()
    assert w.playBtn.isEnabled() and w.exportBtn.isEnabled()
    w.search.setFocus()
    QTest.keyClicks(w.search, "snf")
    assert w.mediaStack.currentIndex() == 2 and len(w.d) == 1
    w.search.clear()
    assert not w.bin.item(0).isHidden()
    w.search.setText("列车")
    assert w.mediaStack.currentIndex() == 1
    w.search.clear()
    QTest.qWait(50)
    check_values(w)
    scale = w.fields["scale"]
    QTest.mouseMove(scale)
    QTest.qWait(60)
    capture(w.inspector.parentWidget(), "sky-hover")
    QTest.mouseClick(scale, Qt.LeftButton)
    scale.selectAll()
    assert scale.lineEdit().selectedText() == str(scale.value())
    QTest.keyClicks(scale, "85")
    assert scale.hasFocus() and scale.value() == 100
    capture(w.inspector.parentWidget(), "sky-focus")
    QTest.keyClick(scale, Qt.Key_Escape)
    assert scale.text() == "100" and w.d[0]["scale"] == 100
    field = w.fields["x"]
    field.setFocus()
    field.selectAll()
    QTest.keyClick(field, Qt.Key_N)
    assert w.line.snap
    QTest.keyClicks(field, "-136")
    QTest.keyClick(field, Qt.Key_Escape)
    assert field.value() == 0 and field.text() == "0", field.text()
    field.selectAll()
    QTest.keyClicks(field, "-40")
    QTest.keyClick(field, Qt.Key_Return)
    assert w.d[0]["x"] == -40, w.d
    field.selectAll()
    QTest.keyClick(field, Qt.Key_Delete)
    assert len(w.d) == 1
    QTest.keyClick(field, Qt.Key_Escape)
    line = w.line
    line.setFocus()
    QTest.keyClick(line, Qt.Key_N)
    assert not line.snap
    QTest.keyClick(line, Qt.Key_N)
    assert line.snap
    start = line.bounds(w.d[0]).center()
    QTest.mouseClick(line, Qt.LeftButton, pos=start)
    assert w.clock.text() == tc(w.f)
    QTest.mouseClick(w.keyButtons["motion"], Qt.LeftButton)
    mark = w.f
    assert w.d[0]["motion"][0][0] == mark
    w.seek(1)
    QTest.mouseClick(
        line,
        Qt.LeftButton,
        pos=QPoint(line.x(mark) + 3, line.bounds(w.d[0]).bottom() - 9),
    )
    assert w.f == mark and w.keyButtons["motion"].property("marked")
    QTest.keyClick(line, Qt.Key_Right)
    assert w.f == mark + 1
    end = start - QPoint(-5, line.row)

    def drag():
        QTest.mousePress(line, Qt.LeftButton, pos=start)
        QTest.mouseMove(line, end)

    def release():
        QTest.mouseRelease(line, Qt.LeftButton, pos=end)

    def lock():
        QTest.mouseClick(line, Qt.LeftButton, pos=QPoint(EDGE - 16, end.y()))

    lock()
    assert 1 in line.locked
    drag()
    assert line.invalid and not line.hint
    capture(line, "locked")
    release()
    assert w.d[0]["track"] == 0
    lock()
    drag()
    assert line.hint and line.hint["start"] == 0
    capture(line, "moving")
    QTest.keyClick(line, Qt.Key_Escape)
    release()
    assert w.d[0]["track"] == 0
    drag()
    release()
    assert w.d[0]["track"] == 1 and w.d[0]["start"] == 0
    QTest.keyClick(line, Qt.Key_Z, Qt.ControlModifier)
    assert w.d[0]["track"] == 0
    seen = []

    def closeMenu():
        menu = QApplication.activePopupWidget()
        if menu:
            seen.extend(action.text() for action in menu.actions())
            capture(menu, "context")
            menu.close()

    QTimer.singleShot(140, closeMenu)
    QTest.mouseClick(line, Qt.RightButton, pos=start)
    assert "分割" in seen and "锁定 T1" in seen, seen
    w.zoomSlider.setValue(72)
    assert w.z > 2
    QTest.keyClick(line, Qt.Key_F)
    assert line.x(150) < line.width()
    dock = w.findChild(QDockWidget, "属性")
    floating = dock.titleBarWidget().findChildren(QToolButton)[0]
    QTest.mouseClick(floating, Qt.LeftButton)
    QTest.qWait(100)
    assert dock.isFloating()
    capture(dock, "floating")
    QTest.mouseClick(floating, Qt.LeftButton)
    QTest.qWait(100)
    assert not dock.isFloating()
    dock.hide()
    w.panels.actions()[-1].trigger()
    QTest.qWait(100)
    assert dock.isVisible() and not dock.isFloating()
    # Rapidly scrub across two segment boundaries and verify the final paint.
    from PySide6.QtGui import QColor

    from preview import SPAN

    for i in (0, 1, 59, 60, 61, 119, 120, 121):
        frame = QImage(80, 45, QImage.Format_RGB32)
        frame.fill(QColor(i, 42, 17))
        w.ram.put(w.preview.frame_key(i), frame)
    line.setFocus()
    start = QPoint(line.x(1), 12)
    QTest.mousePress(line, Qt.LeftButton, pos=start)
    for i in (59, 60, 119, 120, 121, 61, 60):
        end = QPoint(line.x(i), 12)
        QTest.mouseMove(line, end)
    QTest.mouseRelease(line, Qt.LeftButton, pos=end)
    assert w.f == SPAN and w.view.img.pixelColor(10, 10).red() == SPAN
    assert not w.timer.isActive()
    QTest.qWait(220)
    assert "RAM" in w.cacheInfo.text() and "DISK" in w.cacheInfo.text()
    assert w.f == SPAN and w.view.img.pixelColor(10, 10).red() == SPAN
    w.replace([], None, [])
    assert w.ram.used == 0
    assert not w.thumbs and w.bin.count() == 0
    print("workspace interactions passed")


if __name__ == "__main__":
    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    with tempfile.TemporaryDirectory() as tmp:
        w = Editor(tmp)
        try:
            exercise(w, Path(tmp))
        finally:
            w.saved = w.d
            w.close()

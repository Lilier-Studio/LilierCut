"""Shared Lilier colors and device-independent vector icons."""

from functools import lru_cache
from random import Random

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QLinearGradient,
    QBrush,
    QColor,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGraphicsBlurEffect, QGraphicsScene

# Graphite working surfaces. Keep Lilier sky for decisions and focus.
SKY, INK, DARK = "#98C6E4", "#4B5B7D", "#111C2A"
ICE, MIST, BLUE, AZURE = "#D9E8F2", "#91B4CB", "#477AC3", "#75B8E0"
STAGE = "#0E1015"
BASE, CANVAS, BLACK = "#090A0C", "#101114", "#050608"
BAR, PANEL, HEADER = "#121315", "#191A1D", "#232529"
RAISED, HOVER, FIELD = "#303237", "#3D4149", "#101114"
TEXT, MUTED, DISABLED = "#E7E8EB", "#B3B6BE", "#92969F"
EDGE_COLOR, DIV, FOCUS, VALUE = "#797F89", "#313339", SKY, "#B4D8F2"
LIGHT, FAINT, DIM = "#F5F7FA", "#CCD0D8", DISABLED
RULER, TRACK, ALT, GRID = "#151619", "#1C1D20", "#202125", "#303136"
HEAD, READY, WARN, ERROR = "#FFBC73", "#8CD0C5", "#FFD28B", "#FF9FAB"
VIDEO, AUDIO, IMAGE, WAVE = "#2E4A63", "#214C47", "#4D4566", "#97BDD4"
BODY = ("Noto Sans SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Yu Gothic UI")
TITLE = ("Alibaba PuHuiTi 3.0", *BODY)
MONO = ("Cascadia Mono", "Consolas", *BODY)
TRACK_WIDTH, RULER_HEIGHT = 110, 34

# Only the editor's own light field is diffused. Media, text and the desktop
# never become input to the blur, including when a dock is floated.
FROST, GLINT = "#151619", "#B4D5ED"


@lru_cache(maxsize=1)
def _frost_material():
    source = QPixmap(320, 224)
    source.fill(QColor(BASE))
    with QPainter(source) as p:
        p.setPen(Qt.NoPen)
        p.rotate(-31)
        for x, y, w, h, tint in [
            (-72, 19, 214, 70, "#92A4B6"),
            (-98, 128, 183, 40, "#5A5A64"),
            (-100, 210, 190, 36, "#898995"),
            (130, 204, 240, 65, "#A5AEB6"),
            (38, 292, 185, 60, "#626779"),
        ]:
            p.setBrush(QColor(tint))
            p.drawEllipse(x, y, w, h)
    scene = QGraphicsScene()
    item = scene.addPixmap(source)
    blur = QGraphicsBlurEffect()
    blur.setBlurRadius(29)
    item.setGraphicsEffect(blur)
    diffuse = QImage(256, 160, QImage.Format_RGB32)
    diffuse.fill(QColor(BASE))
    with QPainter(diffuse) as p:
        scene.render(p, QRectF(diffuse.rect()), QRectF(32, 32, 256, 160))
    # Stable, fine grain also breaks up bands on 8-bit displays.
    grain = QImage(128, 128, QImage.Format_Indexed8)
    grain.setColorTable([QColor(210, 236, 255, i).rgba() for i in range(3)])
    grain.bits()[:] = bytes(Random(31).choices(range(3), k=grain.sizeInBytes()))
    return diffuse, QBrush(grain.convertToFormat(QImage.Format_ARGB32_Premultiplied))


def frost(p, rect, layer):
    diffuse, grain = _frost_material()
    # Sample different parts of one light field for each plane.
    region, opacity = {
        "library": ((0, 0, 105, 160), 231),
        "inspector": ((151, 0, 105, 160), 231),
        "header": ((0, 36, 256, 24), 217),
        "main": ((0, 9, 256, 24), 221),
        "transport": ((0, 96, 256, 24), 220),
    }[layer]
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawImage(QRectF(rect), diffuse, QRectF(*region))
    tint = QColor(FROST)
    tint.setAlpha(opacity)
    p.fillRect(rect, tint)
    p.fillRect(rect, grain)
    # Reflected light falls off across the glass instead of outlining every box.
    rim = QLinearGradient(rect.left(), 0, rect.right(), 0)
    alpha = 46 if layer in ("main", "header", "transport") else 25
    for x, amount in ((0, 0.2), (0.21, 1), (0.62, 0.12), (1, 0.55)):
        c = QColor(GLINT)
        c.setAlpha(round(alpha * amount))
        rim.setColorAt(x, c)
    p.fillRect(rect.left(), rect.top(), rect.width(), 1, rim)
    p.restore()


PATHS = {
    "transition": "M3 5h18v14H3ZM3 5l18 14M3 19 21 5",
    "aiEdit": "M3 6h7M3 12h5M3 18h11M16 3l1.7 5.3L23 10l-5.3 1.7L16 17l-1.7-5.3L9 10l5.3-1.7Z",
    "down": "M6 9l6 6 6-6",
    "up": "M6 15l6-6 6 6",
    "moveUp": "M12 20V4m-6 6 6-6 6 6",
    "moveDown": "M12 4v16m-6-6 6 6 6-6",
    "bounceIn": "M3 4l6 16 6-11 5 9m-6-1 6 1 1-6",
    "bounceOut": "M3 19l5-9 6 10 6-16m-6 3 6-3 2 6",
    "check": "M5 12l5 5 9-10",
    "open": "M2 18V5h7l2 2h8v3M2 19l3-9h17l-3 9Z",
    "save": "M4 3h13l4 4v14H4ZM8 3v7h8V3M8 21v-7h9v7",
    "add": "M5 12h14M12 5v14",
    "import": "M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
    "export": "M12 15V3m-5 5 5-5 5 5M4 15v5h16v-5",
    "undo": "M9 5 3 11l6 6M4 11h10q7 0 7 8",
    "redo": "M15 5l6 6-6 6m5-6H10q-7 0-7 8",
    "bin": "M3 7V4h7l2 3h9v13H3ZM3 10h18",
    "video": "M2 5h20v14H2ZM6 5v14M18 5v14M2 10h4m12 0h4M2 14h4m12 0h4",
    "image": "M3 4h18v16H3ZM3 17l6-6 5 5 3-3 4 4M15 8a1 1 0 1 0 2 0 1 1 0 1 0-2 0",
    "audio": "M2 10v4m4-8v12m4-15v18m4-13v8m4-11v14m4-10v6",
    "monitor": "M2 4h20v13H2ZM12 17v4m-5 0h10",
    "props": "M4 6h4m5 0h7M4 17h8m5 0h3M8 6a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M12 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
    "panel": "M3 4h18v16H3ZM3 14h18M15 4v10",
    "compound": "M3 3h13v13H3ZM8 8h13v13H8Z",
    "shape": "M3 3h12v12H3ZM21 15a6 6 0 1 1-12 0 6 6 0 0 1 12 0",
    "title": "M4 7V4h16v3M12 4v16m-4 0h8",
    "matte":"M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0M5 4h3m8 0h3M5 20h3m8 0h3",
    "null": "M4 4h16v16H4zM8 12h8m-4-4v8",
    "adjustment": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18v18M15 6v12m3-10v8",
    "timeline": "M3 5h18M3 10h9v4H3Zm7 7h11v4H10ZM16 3v9",
    "close": "M6 6l12 12M6 18 18 6",
    "float": "M9 4h11v11h-3M4 9h11v11H4Z",
    "start": "M5 5v14m14-14L9 12l10 7Z",
    "prev": "M5 5v14m13-14-7 7 7 7",
    "next": "M19 5v14M6 5l7 7-7 7",
    "end": "M19 5v14M5 5l10 7-10 7Z",
    "play": "M6 3l14 9-14 9Z",
    "pause": "M5 4h5v16H5Zm9 0h5v16h-5Z",
    "split": "M4 4h5v16H4ZM15 4h5v16h-5ZM12 2v20",
    "copy": "M9 9h12v12H9ZM5 15H3V3h12v2M12 15h6m-3-3v6",
    "delete": "M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3M10 10v7m4-7v7",
    "ripple": "M1 12h6l-3-3m0 6 3-3m16 0h-6l3-3m0 6-3-3M10 4h4v16h-4Z",
    "snap": "M4 4v9a8 8 0 0 0 16 0V4h-5v9a3 3 0 0 1-6 0V4ZM4 9h5m6 0h5",
    "fit": "M3 4v16m18-16v16M7 12h10m-7-3-3 3 3 3m4-6 3 3-3 3",
    "minus": "M5 12h14",
    "lock": "M5 10h14v11H5ZM8 10V7a4 4 0 1 1 8 0v3M12 14v3",
    "unlock": "M5 10h14v11H5ZM8 10V7a4 4 0 1 1 8 0M12 14v3",
    "key": "M12 3l9 9-9 9-9-9Z",
    "marked": "M12 3l9 9-9 9-9-9Z",
    "left": "M15 6l-6 6 6 6",
    "right": "M9 6l6 6-6 6",
    "reset": "M4 4v6h6M4 10a8 8 0 1 1 1 7",
    "transform": "M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5M9 12h6m-3-3v6",
    "color": "M18 8a6 6 0 1 1-12 0 6 6 0 1 1 12 0M15 15a6 6 0 1 1-12 0 6 6 0 1 1 12 0M21 15a6 6 0 1 1-12 0 6 6 0 1 1 12 0",
    "fx": "M4 19h2q2 0 3-7t4-7h2M5 10h8m0 4 6 6m0-6-6 6",
    "cursor": "M5 3l15 10-7 1-4 7Z",
    "search": "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
}
LOGO = f'<path fill="{SKY}" d="M3 2h6v13h12l-5 6H3Z"/><path fill="{LIGHT}" d="M12 2h10L12 13Z"/>'


@lru_cache(maxsize=300)
def glyph(name, color=MUTED, size=16):
    fill = color if name in ("play", "pause", "marked") else "none"
    body = (
        LOGO
        if name == "logo"
        else f'<path stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="{fill}" d="{PATHS[name]}"/>'
    )
    renderer = QSvgRenderer(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>'.encode()
    )
    px = QPixmap(size * 2, size * 2)
    px.fill(Qt.transparent)
    p = QPainter(px)
    renderer.render(p, QRectF(px.rect()))
    p.end()
    px.setDevicePixelRatio(2)
    return px


@lru_cache(maxsize=128)
def icon(name, color=MUTED):
    result = QIcon()
    inverse = color in (LIGHT, FAINT, SKY)
    for mode, tint in [
        (QIcon.Normal, color),
        (QIcon.Active, LIGHT if inverse else color),
        (
            QIcon.Disabled,
            EDGE_COLOR
            if name in ("moveUp", "moveDown", "left", "right", "key", "marked", "reset")
            else DIM
            if inverse
            else DISABLED,
        ),
    ]:
        for state in (QIcon.On, QIcon.Off):
            result.addPixmap(
                glyph(
                    name,
                    SKY if state == QIcon.On and mode != QIcon.Disabled else tint,
                    20,
                ),
                mode,
                state,
            )
    return result


@lru_cache(maxsize=32)
def font(size, mono=False, bold=False):
    f = QFont()
    f.setFamilies(MONO if mono else BODY)
    f.setStyleStrategy(QFont.PreferAntialias)
    f.setHintingPreference(QFont.PreferNoHinting)
    f.setPixelSize(size)
    f.setBold(bold)
    return f


STYLE = """
QWidget {background:@PANEL;color:@TEXT;font:13px @BODY;selection-background-color:@INK;selection-color:@LIGHT}
QMainWindow::separator {background:@BASE;width:4px;height:4px}
QMainWindow::separator:hover {background:@AZURE}
QWidget#spacer,QSizeGrip,QLabel,QMenuBar,QMenuBar::item,QToolButton,QCheckBox,QSlider,QToolBar {background:transparent}
QLabel,QCheckBox {color:@MUTED}
QToolBar {border:0;spacing:4px;padding:2px 6px}
QToolBar#main,QToolBar#transport {background:transparent;color:@TEXT}
GlassPanel,GlassPanel .QWidget,GlassPanel QScrollArea,GlassPanel QStackedWidget,GlassPanel MediaList,GlassPanel EffectParameter,GlassPanel EffectRow {background:transparent}
QToolBar#main QLabel#brand {font:bold 16px @TITLE;color:@ICE;padding-right:10px}
QLabel#time {font:bold 15px @MONO;color:@VALUE;padding:0 6px}
QLabel#data {font:12px @MONO;padding:0 6px;color:@MUTED}
QLabel#section,QLabel#title {color:@TEXT;font:bold 13px @TITLE}
QLabel#dropEffect {background:@INK;color:@LIGHT;font:bold 13px @TITLE;border-bottom:2px solid @SKY}
QLabel#title {padding:0 2px}
QLabel#brand {padding-left:2px}
QLabel#projectData {font:13px @MONO;color:@TEXT}
QLabel#count {color:@MUTED;background:rgba(0,0,0,45);border-top:1px solid rgba(255,255,255,14);font-size:12px}
QMenuBar::item {padding:4px 8px;border-radius:4px}
QMenu,QToolTip {background:@HEADER;color:@TEXT;border:1px solid @DIV;padding:4px}
QMenu::item {padding:5px 24px;border-radius:4px}
QMenu::separator {height:1px;background:@DIV;margin:4px}
QMenuBar::item:selected,QMenu::item:selected,QListWidget::item:selected {background:@HOVER;color:@LIGHT}
QToolBar::separator,QFrame#rule {background:rgba(255,255,255,26);width:1px;margin:4px}
QDockWidget,QListWidget,QScrollArea {border:none}
QTabBar::tab {background:@BAR;color:@MUTED;padding:4px 12px;border-bottom:2px solid @BAR}
QTabBar::tab:hover {background:@HOVER;color:@LIGHT}
QTabBar::tab:selected {background:@HEADER;color:@SKY;border-bottom:2px solid @SKY}
QTabBar::tab:focus {border-bottom-color:@LIGHT}
QMainWindow > QTabBar::tab {padding:4px 6px}
QMainWindow > QTabBar::scroller {width:52px}
QTabBar#toolTabs::tab {padding:4px 3px}
QTabBar#toolTabs::scroller {width:46px}
QTabBar QToolButton {background:@BAR;border-radius:0;padding:0}
QTabBar QToolButton:disabled {background:@BAR}
QWidget#header,QWidget#group {background:transparent}
QFrame#groupRule {background:rgba(255,255,255,22)}
QToolButton,QPushButton {border:2px solid transparent;border-radius:6px;padding:0 3px;min-height:22px}
QToolButton {min-width:16px;color:@FAINT}
QPushButton {background:rgba(255,255,255,20);border:1px solid rgba(255,255,255,12);border-top-color:rgba(255,255,255,29);padding:1px 9px}
QToolButton#play:enabled {background:rgba(255,255,255,17);border:1px solid rgba(255,255,255,26);padding:1px 6px;border-radius:8px}
QToolButton#play:enabled:hover {background:@HOVER;border-color:@SKY}
QToolButton#play:enabled:pressed {background:@INK;border-color:@LIGHT}
QToolButton#play:enabled:focus {border:2px solid @FOCUS;padding:0 5px}
QToolButton:hover,QPushButton:hover,QListWidget::item:hover {background:@HOVER;color:@LIGHT}
QToolButton:checked {background:rgba(152,198,228,22);color:@SKY;border-bottom-color:@SKY}
QToolButton:checked:hover {background:@RAISED}
QToolButton:pressed,QPushButton:pressed,QToolButton:checked:pressed {background:@INK;color:@LIGHT;border-color:@SKY}
QPushButton#primary,QToolButton#primary {padding:0 12px;min-height:24px;border:2px solid transparent}
QPushButton#primary:enabled,QToolButton#primary:enabled,QPushButton#confirm:enabled,QPushButton#trimApply:enabled {background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 @GLINT,stop:1 @SKY);color:@DARK;font:bold 13px @TITLE}
QPushButton#primary:enabled:hover,QToolButton#primary:enabled:hover,QPushButton#confirm:enabled:hover,QPushButton#trimApply:enabled:hover {background:@ICE}
QPushButton#primary:enabled:pressed,QToolButton#primary:enabled:pressed,QPushButton#confirm:enabled:pressed,QPushButton#trimApply:enabled:pressed {background:@AZURE;color:@DARK;border-color:@AZURE}
QToolButton:disabled,QPushButton:disabled,QCheckBox:disabled,QLabel:disabled,QComboBox:disabled,QMenu::item:disabled {color:@DISABLED}
QPushButton:disabled,QToolButton#primary:disabled {background:@HEADER;border-color:transparent}
QToolButton:disabled {background:transparent;border-color:transparent}
QListWidget {border:2px solid transparent}
QToolButton:focus,QPushButton:focus,QListWidget:focus {border:2px solid @FOCUS}
QToolButton#textPreset {min-height:50px;padding:0;background:@HEADER;font-size:12px}
QToolButton#textPreset[compact="true"] {min-height:34px}
QToolButton#textPreset[transition="true"] {min-height:52px}
QToolButton#textPreset:hover {background:@HOVER;border-color:@MIST}
QToolButton#textPreset:checked,QToolButton#textPreset:pressed {background:@INK;color:@LIGHT;border-color:@SKY}
QToolButton#textPreset:focus {border-color:@LIGHT}
QToolButton#textPreset:disabled {background:@HEADER;color:@DISABLED}
QToolButton#textPreset:checked:disabled {border-color:@EDGE_COLOR}
QPushButton:focus {padding:0 8px}
QToolButton:checked:focus,QToolButton#primary:focus,QPushButton#primary:focus,QPushButton#confirm:focus,QPushButton#trimApply:focus {border-color:@LIGHT}
QCheckBox {spacing:6px}
QCheckBox::indicator {width:12px;height:12px;background:@FIELD;border:1px solid @EDGE_COLOR;border-radius:3px}
QCheckBox::indicator:checked {background:@SKY;border-color:@SKY}
EffectRow QCheckBox::indicator:checked:disabled,TransitionPanel QCheckBox::indicator:checked:disabled {background:@EDGE_COLOR;border-color:@EDGE_COLOR}
QCheckBox::indicator:hover,QCheckBox::indicator:focus {border:2px solid @LIGHT;width:10px;height:10px}
QDialog#pasteAttributes QCheckBox {border:2px solid transparent;border-radius:4px;padding:0 2px}
QDialog#pasteAttributes QCheckBox:enabled:hover {background:@HEADER;color:@LIGHT}
QDialog#pasteAttributes QCheckBox:enabled:pressed {background:@INK;color:@LIGHT}
QDialog#pasteAttributes QCheckBox:enabled:focus {border-color:@FOCUS;color:@LIGHT}
QDoubleSpinBox,QSpinBox,QComboBox,QLineEdit {background:rgba(0,0,0,98);border:1px solid rgba(255,255,255,14);border-bottom-color:rgba(255,255,255,22);border-radius:5px;padding:1px 5px;min-height:20px;color:@TEXT}
QDoubleSpinBox QLineEdit,QSpinBox QLineEdit {background:transparent;border:0;padding:0}
QDoubleSpinBox,QSpinBox {font:13px @MONO;color:@VALUE}
QLineEdit {placeholder-text-color:@MUTED}
QPlainTextEdit {background:@FIELD;border:2px solid transparent;border-radius:4px;padding:4px;selection-background-color:@INK}
QPlainTextEdit:focus {border-color:@FOCUS}
QLabel#aiFrame {background:@BASE;color:@MUTED}
QDialog#shortcuts QTreeWidget::item:hover:!selected {background:@HOVER;color:@LIGHT}
QDialog#shortcuts QLineEdit[recording="true"] {border:2px solid @FOCUS;color:@VALUE;padding:0 4px}
QDialog#aiEditor QListWidget {background:@FIELD}
QDialog#shortcuts QTreeWidget,QDialog#aiEditor QTreeWidget {background:@FIELD;alternate-background-color:@TRACK;border:2px solid transparent}
QDialog#shortcuts QTreeWidget:focus,QDialog#aiEditor QTreeWidget:focus {border-color:@FOCUS}
QDialog#shortcuts QTreeWidget::item,QDialog#aiEditor QTreeWidget::item {padding:4px;border-bottom:1px solid @DIV}
QDialog#shortcuts QTreeWidget::item:selected,QDialog#aiEditor QTreeWidget::item:selected {background:@INK;color:@LIGHT}
QDialog#shortcuts QHeaderView::section,QDialog#aiEditor QHeaderView::section {background:@HEADER;color:@TEXT;padding:4px;border:none;border-right:1px solid @DIV}
QDialog#aiEditor QListWidget::item:selected {background:@INK;color:@LIGHT}
QDialog#dialogue QListWidget {background:@FIELD}
QDialog#dialogue QListWidget::item:selected {background:@INK;color:@LIGHT}
QLabel#speechDuration {color:@VALUE;font:13px @MONO}
QSpinBox:disabled,QComboBox:disabled,QLineEdit:disabled {background:rgba(0,0,0,36);color:@DISABLED;border-color:transparent}
QDoubleSpinBox:hover,QSpinBox:hover,QComboBox:hover,QLineEdit:hover {border-color:@AZURE}
QDoubleSpinBox:focus,QSpinBox:focus,QComboBox:focus,QLineEdit:focus {background:@FIELD;border:2px solid @FOCUS;padding:0 4px}
QPushButton#smallReset {padding:0}
ParameterSlider::sub-page:horizontal:disabled,ParameterSlider::groove:horizontal:disabled {background:@GRID}
ParameterSlider::handle:horizontal:disabled {background:@EDGE_COLOR}
Number {padding:1px 21px 1px 2px}
Number:focus {padding:0 20px 0 1px}
Number::up-button,Number::down-button {subcontrol-origin:border;width:17px;height:11px;background:transparent;border:none;margin-right:2px}
Number::up-button {subcontrol-position:top right;margin-top:1px;border-top-right-radius:4px}
Number::down-button {subcontrol-position:bottom right;margin-bottom:1px;border-bottom-right-radius:4px}
Number[compact="true"] {padding:1px 2px}
Number[compact="true"]:focus {padding:0 1px}
Number::up-button:hover,Number::down-button:hover {background:@HOVER}
Number::up-button:pressed,Number::down-button:pressed {background:@SKY}
Number::up-button:disabled,Number::down-button:disabled {background:@HEADER}
Number::up-arrow,Number::down-arrow {image:none;width:0;height:0}
QSpinBox[unit="帧"] {font-size:12px}
QComboBox::down-arrow {image:none}
QComboBox::drop-down {border:none;width:18px}
QComboBox QAbstractItemView {background:@FIELD;color:@TEXT;selection-background-color:@INK;selection-color:@LIGHT}
QListWidget::item {padding:5px 4px;border-bottom:1px solid @DIV}
QScrollBar:horizontal {background:@BAR;height:10px}
QScrollBar:vertical {background:@PANEL;width:9px}
QScrollBar::handle {background:@EDGE_COLOR;border-radius:3px;min-width:24px;min-height:24px}
QScrollBar::handle:horizontal {margin:2px 0}
QScrollBar::handle:vertical {margin:0 2px}
QScrollBar::handle:hover,QScrollBar::handle:pressed {background:@SKY}
QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent}
QProgressBar {background:@FIELD;color:@LIGHT;border:0;text-align:center}
QProgressBar::chunk {background:@INK}
QStatusBar {background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 @PANEL,stop:0.45 @BAR,stop:1 @FROST);padding:1px 6px 0;font-size:12px;color:@MUTED}
QSlider#eq {border:2px solid transparent;min-width:28px;border-radius:4px}
QSlider#eq:focus {border-color:@SKY}
QSlider#eq::groove:vertical {width:3px;background:@EDGE_COLOR}
QSlider#eq::add-page:vertical {background:@SKY}
QSlider#eq::handle:vertical {height:10px;margin:0 -8px;background:@SKY;border-radius:3px}
QSlider#eq::handle:vertical:hover,QSlider#eq::handle:vertical:focus {background:@LIGHT}
QSlider#eq::handle:vertical:pressed {background:@AZURE}
QSlider::groove:horizontal {height:3px;background:@EDGE_COLOR}
QSlider::sub-page:horizontal {background:@SKY}
QSlider::handle:horizontal {background:@SKY;width:11px;margin:-4px 0;border-radius:5px}
QSlider::handle:horizontal:hover,QSlider::handle:horizontal:focus {background:@LIGHT}
QSlider#photoFocus::groove:horizontal:disabled,QSlider#photoFocus::sub-page:horizontal:disabled {background:@GRID}
QSlider#photoFocus::handle:horizontal:disabled {background:@HOVER}
QSlider#photoFocus {border:2px solid transparent;min-height:20px}
QSlider#photoFocus:focus {border:2px solid @FOCUS;border-radius:4px}
QStatusBar::item {border:0}
QLabel#cacheInfo {color:@MUTED;font:12px @MONO;padding:0 6px}
"""
for role, families in (("BODY", BODY), ("TITLE", TITLE), ("MONO", MONO)):
    STYLE = STYLE.replace("@" + role, ", ".join(f'"{f}"' for f in families))
for role, value in list(globals().items()):
    if isinstance(value, str) and value.startswith("#"):
        STYLE = STYLE.replace("@" + role, value)

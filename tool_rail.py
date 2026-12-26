"""Right-hand editing tools. Each page owns a draft and optional inline steps."""

from PySide6.QtCore import Qt, QEvent, QSignalBlocker
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QScrollArea,
    QStackedWidget,
    QTabBar,
    QSizePolicy,
)
from ai_ui import button, text
from workspace import GlassPanel, Header


class Navigation(QTabBar):
    def __init__(self):
        super().__init__()
        self.setObjectName("toolTabs")
        self.setUsesScrollButtons(True)
        self.setExpanding(True)
        self.setElideMode(Qt.ElideNone)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("剪辑工具分类")
        self.setToolTip("左右拖动、滚轮或方向键切换工具")
        self.start = None
        self.delta = 0

    def event(self, event):
        if event.type() == QEvent.ShortcutOverride and event.key() in (
            Qt.Key_Left,
            Qt.Key_Right,
            Qt.Key_Home,
            Qt.Key_End,
        ):
            event.accept()
            return True
        return super().event(event)

    def step(self, direction):
        self.setCurrentIndex(
            max(0, min(self.count() - 1, self.currentIndex() + direction))
        )

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Home, Qt.Key_End):
            self.setCurrentIndex(0 if event.key() == Qt.Key_Home else self.count() - 1)
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        angle = event.angleDelta()
        pixels = event.pixelDelta()
        self.delta += (pixels.x() or pixels.y()) * 3 or angle.x() or angle.y()
        if abs(self.delta) >= 100:
            self.step(-1 if self.delta > 0 else 1)
            self.delta = 0
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.start = event.position().x()
            self.setFocus()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.start is None or event.button() != Qt.LeftButton:
            return super().mouseReleaseEvent(event)
        dx = event.position().x() - self.start
        self.start = None
        if abs(dx) > 26:
            self.step(-1 if dx > 0 else 1)
        else:
            index = self.tabAt(event.position().toPoint())
            if index >= 0:
                self.setCurrentIndex(index)


class Form(QWidget):
    """Keep the action row in reach when the inspector gets short."""

    def __init__(self, parent):
        super().__init__(parent)
        self.stack = QStackedWidget()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.stack)
        main = QWidget()
        self.stack.addWidget(main)
        self.outer = QVBoxLayout(main)
        self.outer.setContentsMargins(8, 5, 8, 6)
        self.outer.setSpacing(4)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setMinimumHeight(60)
        self.scroll.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        content = QWidget()
        self.form = QVBoxLayout(content)
        self.form.setContentsMargins(0, 1, 4, 2)
        self.form.setSpacing(6)
        self.form.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(content)
        self.outer.addWidget(self.scroll, 1)
        self.status = text("", "muted")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.outer.addWidget(self.status)
        self.actions = QHBoxLayout()
        self.outer.addLayout(self.actions)
        self.child = None
        self.task = None

    def footer(self):
        self.actions.addStretch()
        self.cancelBtn = button("取消", self.reject)
        self.cancelBtn.setToolTip("取消本页修改    Esc")
        self.actions.addWidget(self.cancelBtn)
        self.actions.addWidget(self.applyBtn)

    def push(self, page):
        self.child = page
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        page.setFocus()

    def pop(self):
        page, self.child = self.child, None
        if page:
            page.dispose()
            self.stack.removeWidget(page)
            page.deleteLater()
            self.stack.setCurrentIndex(0)
            self.setFocus()

    def dispose(self):
        self.pop()
        if self.task:
            self.task.cancel()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if self.child:
                self.child.reject()
            else:
                self.reject()
        else:
            super().keyPressEvent(event)


class ToolPage(Form):
    def __init__(self, w, title):
        super().__init__(w.rail)
        self.setAccessibleName(title)
        self.w = w
        self.doc = w.d
        self.index = w.i
        self.selected = w.selection()
        self.applyBtn = button("应用", self.submit, True)

    def apply(self, op, **kw):
        rail = self.w.rail
        rail.applying = self
        try:
            return self.w.apply(op, **kw)
        finally:
            rail.applying = None

    def commit(self, op, **kw):
        if self.doc is not self.w.d or (
            op not in ("aspect", "captions") and self.w.selection() != {self.index}
        ):
            self.status.setText("工程或选择已改变，请重新选择工具")
        elif self.apply(op, **kw):
            self.accept()
            self.w.note("已应用 · " + self.w.hint("undo", "撤销"))
        else:
            self.status.setText(self.w.statusBar().currentMessage() or "没有变化")

    def accept(self):
        self.w.rail.finish(self)

    def reject(self):
        self.w.rail.finish(self)

    def hideEvent(self, event):
        if hasattr(self, "mix"):
            self.mix.stop()
        super().hideEvent(event)


class ToolRail(GlassPanel):
    def __init__(self, w, right):
        super().__init__("inspector")
        from audio_ui import AudioPage, StemPage
        from basics_ui import Captions, TimePage, CanvasPage
        from sound_ui import FadePage
        from framing_ui import FramingPage

        self.w, self.right = w, right
        self.applying = None
        self.setMinimumWidth(282)
        self.dock = w.dock("剪辑工具", self, Qt.RightDockWidgetArea)
        Header("剪辑工具", "props", self.dock)
        w.tabifyDockWidget(right, self.dock)
        self.pages = {}
        self.tools = {
            "音频": (w.processAction, AudioPage),
            "淡化": (w.fadeAction, FadePage),
            "人声分离": (w.stemAction, StemPage),
            "字幕": (w.captionAction, Captions),
            "变速": (w.timeAction, TimePage),
            "裁剪": (w.frameAction, FramingPage),
            "画幅": (w.aspectAction, CanvasPage),
        }
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        self.tabs = Navigation()
        self.tabs.installEventFilter(self)
        self.stack = QStackedWidget()
        box.addWidget(self.tabs)
        box.addWidget(self.stack, 1)
        self.hint = text("", "muted")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setMargin(12)
        self.stack.addWidget(self.hint)
        for key in self.tools:
            self.tabs.addTab(key)
        self.tabs.currentChanged.connect(self.activate)
        self.dock.visibilityChanged.connect(self.visibility)
        self.dock.installEventFilter(self)
        self.workers = set()

    @property
    def current(self):
        return self.pages.get(self.tabs.tabText(self.tabs.currentIndex()))

    def visibility(self, visible):
        if visible:
            self.activate()

    def eventFilter(self, obj, event):
        if (
            obj is self.tabs
            and event.type() == QEvent.KeyPress
            and event.key() == Qt.Key_Escape
        ):
            page = self.current
            if page is not None:
                while page.child:
                    page = page.child
                    if not isinstance(page, Form):
                        break
                page.reject()
            else:
                self.right.raise_()
            return True
        if obj is self.dock and event.type() == QEvent.Close:
            self.clear()
        return super().eventFilter(obj, event)

    def open(self, name):
        if self.w.playing:
            self.w.seek(self.w.f)
        with QSignalBlocker(self.tabs):
            self.tabs.setCurrentIndex(list(self.tools).index(name))
        self.dock.show()
        self.dock.raise_()
        self.activate()
        self.tabs.setFocus()
        return self.current

    def activate(self, *_):
        key = self.tabs.tabText(self.tabs.currentIndex())
        action, cls = self.tools[key]
        if not action.isEnabled():
            self.hint.setText(
                {
                    "字幕": "请先添加素材，再编辑工程字幕。",
                    "裁剪": "请选择一个未锁定的画面片段。",
                    "标记": "请先添加素材，再设置标记。",
                    "变速": "请选择一个未锁定的音视频片段。",
                    "人声分离": "请选择一个未锁定且带声音的片段。",
                    "画幅": "请返回主时间轴后调整画幅。",
                }.get(key, "请选择带声音的片段，并解除轨道锁定。")
            )
            self.stack.setCurrentWidget(self.hint)
            return
        if key not in self.pages:
            try:
                page = cls(self.w)
            except ValueError as exc:
                self.hint.setText(str(exc))
                self.stack.setCurrentWidget(self.hint)
                return
            self.stack.addWidget(page)
            self.pages[key] = page
        self.stack.setCurrentWidget(self.pages[key])

    def refresh(self):
        for key, page in list(self.pages.items()):
            if key=="标记":
                page.sync_selection()
            if not self.tools[key][0].isEnabled() or (
                key not in ("画幅", "字幕", "标记")
                and (page.index != self.w.i or page.selected != self.w.selection())
            ):
                self.drop(key)
            elif page.doc is not self.w.d:
                # A different inspector page may commit while this draft is hidden.
                # Rebase only independent parameters. Jobs keep their original input.
                if (
                    self.applying is not None
                    and page is not self.applying
                    and not page.task
                    and not getattr(page.child, "task", None)
                    and key in ("字幕", "音频", "淡化", "画幅")
                    and len(page.doc) == len(self.w.d)
                    and bool(self.w.d)
                    and all(
                        old["length"] == new["length"] and old["start"] == new["start"]
                        for old, new in zip(page.doc, self.w.d)
                    )
                ):
                    page.doc = self.w.d
                    page.sync()
                else:
                    self.drop(key)
        if (
            not self.applying
            and self.isVisible()
            and not self.visibleRegion().isEmpty()
            and not self.current
        ):
            self.activate()

    def drop(self, key):
        page = self.pages.pop(key)
        page.dispose()
        self.stack.removeWidget(page)
        page.deleteLater()

    def finish(self, page):
        foreground = self.current is page or (
            not self.current and not self.visibleRegion().isEmpty()
        )
        for key, item in list(self.pages.items()):
            if item is page:
                self.drop(key)
        if not foreground:
            return
        if self.dock.isFloating() or self.right.isHidden():
            self.dock.hide()
        else:
            self.right.raise_()
        self.w.line.setFocus()

    def clear(self):
        for key in list(self.pages):
            self.drop(key)

    def worker_done(self):
        self.workers.discard(self.sender())

    def shutdown(self):
        self.clear()
        for worker in list(self.workers):
            worker.requestInterruption()
            worker.wait()

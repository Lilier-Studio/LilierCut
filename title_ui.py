"""Three contextual inspector docks edit one non-modal title draft."""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLineEdit,
    QTabBar,
    QVBoxLayout,
)

import core
import layers
from creative_ui import TitlePreview
from timeline import tc
from title_presets import PresetGallery, TITLES, FIELDS, split_templates, store_library
from workspace import FocusedButton, GlassPanel, Header, Number, label


class TitlePage(GlassPanel):
    def __init__(self, panel, scope):
        super().__init__("inspector")
        self.panel = panel
        self.scope = scope
        self.active = False
        self.setMinimumWidth(282)
        appearance = scope == "style"
        title = "文字" if appearance else TITLES[scope]
        self.dock = panel.w.dock(title, self, Qt.RightDockWidgetArea)
        header = Header(title, "title", self.dock)
        self.context = label("", "muted")
        self.context.setMinimumWidth(0)
        self.context.setAttribute(Qt.WA_TransparentForMouseEvents)
        header.layout().insertWidget(2, self.context)
        panel.w.tabifyDockWidget(panel.right, self.dock)
        self.dock.hide()
        self.dock.toggleViewAction().setEnabled(False)

        from PySide6.QtWidgets import QStackedLayout, QWidget

        self.stack = QStackedLayout(self)
        main = QWidget()
        self.stack.addWidget(main)
        layout = QVBoxLayout(main)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        self.demo = TitlePreview(panel.w, self, panel.values, scope)
        layout.addWidget(self.demo.frame, 1 if appearance else 2)
        if appearance:
            self.demo.frame.setMinimumHeight(78)
            layout.addWidget(panel.text)
        self.gallery = PresetGallery(panel, scope)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.caption = label("字号" if appearance else "时长", "muted")
        self.number = Number()
        minimum, unit = (10, "px") if appearance else (1, "帧")
        name = "字号" if appearance else title[:2] + "时长"
        self.number.setAccessibleName(name)
        self.number.setRange(minimum, 600)
        self.number.set_unit(unit)
        self.number.setFixedWidth(82)
        self.number.setToolTip(f"{name} {minimum}–600 {unit}")
        self.number.valueChanged.connect(lambda: panel.field_changed(scope))
        self.caption.setBuddy(self.number)
        row.addWidget(self.caption)
        row.addWidget(self.number)
        row.addSpacing(4)
        if appearance:
            panel.choose.setFixedWidth(30)
            row.addWidget(panel.choose)
            row.addWidget(panel.color, 1)
        else:
            row.addStretch()
            row.addWidget(self.gallery.importBtn)
        layout.addLayout(row)
        layout.addWidget(self.gallery, 2 if appearance else 3)
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(self.demo.play)
        if appearance:
            self.layoutButton = FocusedButton("排版与花字…")
            self.layoutButton.clicked.connect(panel.typeset)
            footer.addWidget(self.layoutButton)
        footer.addStretch()
        self.cancelBtn = FocusedButton("取消")
        self.cancelBtn.setToolTip("放弃文字和动画草稿    Esc")
        self.cancelBtn.clicked.connect(panel.reset)
        footer.addWidget(self.cancelBtn)
        self.applyBtn = FocusedButton("应用")
        self.applyBtn.setToolTip("一起应用文字、入场和出场设置")
        self.applyBtn.setObjectName("primary")
        self.applyBtn.clicked.connect(panel.commit)
        footer.addWidget(self.applyBtn)
        layout.addLayout(footer)
        self.dock.visibilityChanged.connect(self.visibility)

    def visibility(self, visible):
        # A detached background tab can report false until its offscreen
        # geometry is recovered, even though it is now an independent window.
        self.active = visible or (self.dock.isFloating() and self.dock.isVisible())
        if self.active and self.panel.index is not None:
            self.demo.changed(self.panel.error)
            if self.gallery.job not in self.panel.w.jobs:
                self.gallery.render_icons()
        else:
            self.demo.stop()
            self.panel.w.cancel(self.gallery.job)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.panel.reset()
            return
        super().keyPressEvent(event)


class TitlePanel(QObject):
    def __init__(self, w, right):
        super().__init__(w)
        self.w = w
        self.right = right
        self.source = self.insert = self.index = self.previous = None
        self.loading = False
        self.editable = self.can_apply = False
        self.error = ""
        self.codes = dict(style="plain", entrance="none", exit="none")
        from type_ui import Lines
        from text_render import DEFAULT

        self.layout_options = DEFAULT.copy()
        self.layoutPage = None
        self.text = Lines(self)
        self.text.setPlaceholderText("输入文字，回车换行…")
        self.text.setAccessibleName("文字内容")

        self.color = QLineEdit()
        self.color.setAccessibleName("文字颜色 HEX")
        self.color.setPlaceholderText("#RRGGBB")
        self.color.returnPressed.connect(self.commit)
        self.choose = FocusedButton()
        self.choose.setAccessibleName("选择文字颜色")
        self.choose.setToolTip("选择文字颜色")
        self.choose.clicked.connect(self.choose_color)
        self.pages = {
            key: TitlePage(self, key) for key in ("entrance", "exit", "style")
        }
        self.galleries = {key: page.gallery for key, page in self.pages.items()}
        for page in self.pages.values():
            page.dock.installEventFilter(self)
        self.dock = self.pages["style"].dock
        self.color.textChanged.connect(lambda: self.field_changed("style"))
        self.text.textChanged.connect(self.validate)

    def eventFilter(self, obj, event):
        if isinstance(obj, QTabBar):
            # The global Left/Right shortcuts otherwise step the playhead.
            if (
                event.type() == QEvent.ShortcutOverride
                and obj.hasFocus()
                and event.modifiers() == Qt.NoModifier
                and event.key() in (Qt.Key_Left, Qt.Key_Right)
            ):
                event.accept()
                return True
        elif event.type() == QEvent.Close and self.index is not None:
            if all(
                page.dock is obj or page.dock.isHidden() for page in self.pages.values()
            ):
                if self.insert is not None:
                    self.clear()
                else:
                    self.load(self.editable)
        return super().eventFilter(obj, event)

    def import_titles(self, rows):
        path = self.galleries["style"].path
        library, _ = store_library(path, split_templates(rows))
        for key, gallery in self.galleries.items():
            gallery.populate(library[key])

    def preset(self, scope):
        row = {
            "kind": "title",
            scope: self.codes[scope],
            FIELDS[scope][1]: self.pages[scope].number.value(),
        }
        if scope == "style":
            row["color"] = self.color.text()
        return row

    def typeset(self):
        from type_ui import LayoutPage

        self.show_step(LayoutPage)

    def show_step(self, page):
        if self.layoutPage is None:
            self.layoutPage = page(self)
            stack = self.pages["style"].stack
            stack.addWidget(self.layoutPage)
            stack.setCurrentWidget(self.layoutPage)
            self.layoutPage.body.setFocus()

    def values(self):
        import text_render

        values = {"text": self.text.text()}
        if (
            self.layout_options != text_render.DEFAULT
            or "\n" in values["text"]
            or "layout" in (self.source or {})
        ):
            values["layout"] = self.layout_options.copy()
        for scope in self.pages:
            values.update(self.preset(scope))
        del values["kind"]
        initial = self.source or {}
        for motion, duration in (("entrance", "intro"), ("exit", "outro")):
            if values[motion] == "none":
                for key in (motion, duration):
                    if key not in initial:
                        values.pop(key)
        if values["style"] == "plain" and "style" not in initial:
            del values["style"]
        return values

    def set_fields(self, scope, row):
        field = self.pages[scope].number
        if scope == "style":
            self.codes[scope] = row.get(scope, "plain")
            if "size" in row:
                field.setValue(row["size"])
                self.color.setText(row["color"])
        else:
            self.codes[scope] = row.get(scope, "none")
            default = (
                15
                if self.codes[scope] != "none"
                else max(1, core.canvas.rate(self.w.d) // 2)
            )
            field.setValue(row.get(FIELDS[scope][1], default))

    def use_preset(self, scope, row):
        self.loading = True
        if scope == "style":
            self.layout_options["look"] = "plain"
        self.set_fields(scope, row)
        self.loading = False
        self.validate()
        page = self.pages[scope]
        if scope != "style" and page.active and page.demo.play.isEnabled():
            page.demo.render(True)

    def choose_color(self):
        from type_ui import ColorPage

        self.show_step(ColorPage)

    def field_changed(self, scope):
        if not self.loading:
            self.galleries[scope].select(None)
            self.galleries[scope].match()
            self.validate()

    def validate(self):
        if self.loading or self.index is None:
            return
        values = self.values()
        self.error = ""
        try:
            layers.validate(layers.new("title", 0, 0, 1, **values))
        except ValueError as exc:
            self.error = (
                str(exc) if values["text"].strip() else "请在「文字」中输入内容"
            )
        color = QColor(values["color"])
        swatch = QPixmap(16, 16)
        swatch.fill(color if color.isValid() else Qt.transparent)
        self.choose.setIcon(swatch)
        self.galleries["style"].save.setEnabled(
            color.isValid()
            and len(values["color"]) == 7
            and values["color"].startswith("#")
        )
        changed = self.insert is not None or any(
            self.source.get(k) != v for k, v in values.items()
        )
        self.can_apply = self.editable and not self.error and changed
        for scope, page in self.pages.items():
            has_value = self.codes[scope] != "none"
            page.number.setEnabled(has_value)
            page.number.setVisible(has_value)
            page.caption.setVisible(has_value)
            page.applyBtn.setEnabled(self.can_apply)
            page.cancelBtn.setEnabled(changed)
            if page.active:
                page.demo.changed(self.error)

    def clear(self):
        if self.layoutPage:
            self.layoutPage.reject()
        self.doc = None
        self.source = self.insert = self.index = None
        self.can_apply = False
        active = any(
            page.active and not page.dock.isFloating() for page in self.pages.values()
        )
        for page in self.pages.values():
            page.dock.hide()
            page.dock.toggleViewAction().setEnabled(False)
        previous = self.previous
        self.previous = None
        if (
            active
            and previous
            and not previous.isHidden()
            and not previous.isFloating()
        ):
            previous.raise_()

    def restore(self, version=2):
        if version < 2:
            target = next(
                (
                    dock
                    for dock in (
                        self.right,
                        self.w.effectPanel.dock,
                        self.w.gradePanel.dock,
                        self.w.transitionPanel.dock,
                    )
                    if not dock.isFloating()
                    and self.w.dockWidgetArea(dock) == Qt.RightDockWidgetArea
                ),
                None,
            )
            for scope, page in self.pages.items():
                if version == 1 and scope == "style":
                    continue
                page.dock.setFloating(False)
                if target:
                    self.w.tabifyDockWidget(target, page.dock)
                else:
                    self.w.addDockWidget(Qt.RightDockWidgetArea, page.dock)
                    target = page.dock
        if self.index is None:
            self.clear()
        else:
            self.reveal()

    def reveal(self):
        if self.previous is None:
            self.previous = next(
                (
                    dock
                    for dock in [self.right, *self.w.tabifiedDockWidgets(self.right)]
                    if not dock.visibleRegion().isEmpty() and not dock.isFloating()
                ),
                self.right,
            )
        for page in self.pages.values():
            page.dock.toggleViewAction().setEnabled(True)
            if page.dock.isHidden():
                page.dock.show()
        for bar in self.w.findChildren(QTabBar, options=Qt.FindDirectChildrenOnly):
            if not any(
                bar.tabText(i) in ("文字", "入场动画", "出场动画")
                for i in range(bar.count())
            ):
                continue
            bar.setElideMode(Qt.ElideNone)
            bar.setUsesScrollButtons(True)
            bar.setFocusPolicy(Qt.StrongFocus)
            bar.setAccessibleName("检查器面板")
            bar.installEventFilter(self)
        self.dock.raise_()

    def focus_text(self):
        self.reveal()
        self.dock.activateWindow()
        self.text.setFocus()
        self.text.selectAll()

    def begin(self, track, start, length):
        if self.insert is None:
            self.insert = dict(track=track, start=start, length=length)
            self.doc = self.w.d
            self.selection = self.w.selection()
            self.index = self.w.i
            self.source = None
            self.load()
        self.focus_text()

    def sync(self, clip, editable):
        w = self.w
        if self.insert is not None:
            if (
                w.d is self.doc
                and self.selection == w.selection()
                and self.insert["track"] not in w.line.locked
            ):
                return
            self.clear()
        if not clip:
            if self.index is not None:
                self.clear()
            return
        if clip is self.source and editable == self.editable:
            return
        reveal = self.index != w.i or self.source is None
        self.index, self.source = w.i, clip
        self.load(editable)
        if reveal:
            self.reveal()

    def load(self, editable=True):
        if self.layoutPage:
            self.layoutPage.reject()
        self.editable = editable
        source = self.source or dict(text="", size=96, color="#FFFFFF")
        target = self.insert or source
        title = f"T{target['track'] + 1}  ·  {tc(target['start'], self.w.d)}"
        self.loading = True
        self.text.setText(source["text"])
        import text_render

        self.layout_options = source.get("layout", text_render.DEFAULT).copy()
        for key, page in self.pages.items():
            page.context.setText(
                title if editable else f"T{target['track'] + 1}  ·  已锁定"
            )
            page.context.setToolTip(title)
            page.setEnabled(editable)
            page.applyBtn.setText("添加文字" if self.insert else "应用")
            page.demo.frame.setText("")
            self.set_fields(key, source)
            page.gallery.select(None)
            page.gallery.match()
        self.loading = False
        self.validate()

    def reset(self):
        if self.insert is not None:
            self.clear()
            self.w.refresh()
        elif self.source:
            self.load(self.editable)
        self.w.line.setFocus()

    def commit(self):
        if not self.can_apply:
            return
        w = self.w
        if (
            self.insert is not None
            and self.doc is w.d
            and w.selection() == self.selection
        ):
            if w.apply("layer", kind="title", **self.insert, **self.values()):
                w.note("已添加文字 · 在监视器拖动位置 · 拖动片段边缘调整时长")
                w.line.setFocus()
        elif self.source and w.selection() == {self.index} and w.d[w.i] is self.source:
            if w.apply("layer_style", **self.values()):
                w.note("文字已应用 · " + w.hint("undo", "撤销"))
                w.line.setFocus()

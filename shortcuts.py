"""Editor commands use stable IDs independent of translated or selection-dependent labels."""

import json
from PySide6.QtCore import QEvent, QIODevice, QObject, QSaveFile, Qt
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QAbstractSpinBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

import theme


GROUPS = {
    "文件": {
        "new": "Ctrl+N",
        "open": "Ctrl+O",
        "save": "Ctrl+S",
        "save_as": "Ctrl+Shift+S",
        "import_media": "Ctrl+I",
        "export": "Ctrl+E",
    },
    "编辑": {
        "undo": "Ctrl+Z",
        "redo": "Ctrl+Y",
        "split": "S",
        "duplicate": "Ctrl+D",
        "delete": "Delete",
        "ripple": "Shift+Delete",
        "select_all": "Ctrl+A",
        "group": "Ctrl+G",
        "ungroup": "Ctrl+Shift+G",
        "trim_group": "Ctrl+Alt+T",
        "copy_attrs": "Ctrl+Shift+C",
        "paste_attrs": "Ctrl+Shift+V",
        "detach": "Ctrl+Shift+D",
        "close_gaps": "Ctrl+Alt+G",
    },
    "播放与定位": {
        "play": "Space",
        "prev_frame": "Left",
        "next_frame": "Right",
        "start": "Home",
        "end": "End",
        "prev_clip": "Up",
        "next_clip": "Down",
        "extend_prev": "Shift+Up",
        "extend_next": "Shift+Down",
    },
    "时间轴": {
        "normal": "V",
        "ripple_trim": "B",
        "roll": "R",
        "magnetic": "G",
        "precise": "Ctrl+Alt+E",
        "snap": "N",
        "add_track": "Ctrl+Shift+T",
        "zoom_out": "-",
        "zoom_in": "=",
        "fit": "F",
    },
    "标记与范围": {
        "marker": "M",
        "markers": "Ctrl+M",
        "prev_marker": "Ctrl+Shift+M",
        "next_marker": "Shift+M",
        "mark_in": "I",
        "mark_out": "O",
        "jump_in": "Shift+I",
        "jump_out": "Shift+O",
        "clear_range": "Alt+X",
    },
    "关键帧": {
        "prev_key": "[",
        "next_key": "]",
        "toggle_key": "Ctrl+Alt+K",
        "select_keys": "Ctrl+Alt+A",
        "copy_key": "Ctrl+Alt+C",
        "paste_key": "Ctrl+Alt+V",
        "link_keys": "Ctrl+Alt+L",
    },
    "片段与效果": {
        "fade": "Ctrl+Alt+B",
        "framing": "Ctrl+Alt+F",
        "time": "Ctrl+Alt+R",
        "captions": "Ctrl+Alt+S",
        "ai": "Ctrl+Alt+I",
        "dialogue": "Ctrl+Alt+D",
        "transition": "Ctrl+Alt+X",
    },
    "图层与轨道": {
        "adjustment": "Ctrl+Alt+Y",
        "title": "Ctrl+Alt+W",
        "matte": "Ctrl+Alt+H",
        "nest": "Ctrl+Alt+N",
        "edit_layer": "Ctrl+Return",
        "expand": "Ctrl+Alt+U",
        "mute": "Alt+Shift+M",
        "solo": "Alt+Shift+S",
    },
}

# Local controls can reuse a workspace shortcut, e.g. Delete has three targets.
LOCAL = {
    "remove_effect": ("效果行", "删除效果", "Delete"),
    "insert_node": ("节点编辑", "插入节点", "Insert"),
    "remove_node": ("节点编辑", "删除节点", "Delete"),
}
DEFAULTS = {k: v for group in GROUPS.values() for k, v in group.items()}
DEFAULTS.update({k: v for k, (_, _, v) in LOCAL.items()})
DEFAULTS = {k: QKeySequence(v).toString() for k, v in DEFAULTS.items()}


def tip(action, text=None):
    return (text or action.text()) + ("    " + action.shortcut().toString()).rstrip()


def validate(keys, names):
    used = {}
    for command, text in keys.items():
        if not text:
            continue
        seq = QKeySequence(text)
        if (
            seq.count() != 1
            or not seq.toString()
            or seq[0].key()
            in (
                Qt.Key_unknown,
                Qt.Key_Escape,
                Qt.Key_Tab,
                Qt.Key_Backtab,
                Qt.Key_Menu,
            )
            or seq.toString() in ("Shift+F10", "Alt+F4")
        ):
            return f"「{names[command]}」的按键无效或已保留，请换一个组合。"
        scope = "节点编辑" if command in ("insert_node", "remove_node") else "工作区"
        pair = (scope, seq[0].toCombined())
        if pair in used:
            if {command, used[pair]} == {"delete", "remove_effect"}:
                continue
            return f"{text} 同时用于「{names[used[pair]]}」和「{names[command]}」，请修改或清除其中一个。"
        used[pair] = command
    return ""


class Shortcuts(QObject):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.path = w.preset_root / "shortcuts.json"
        self.actions = {
            a.property("command"): a
            for a in w.findChildren(QAction)
            if a.property("command")
        }
        self.names = {k: a.text() for k, a in self.actions.items()}
        self.names.update({k: v[1] for k, v in LOCAL.items()})
        self.names.update(
            play="播放 / 暂停",
            import_media="导入素材",
            mute="当前轨道静音",
            solo="当前轨道独奏",
        )
        for action in self.actions.values():
            action.installEventFilter(self)
        keys = DEFAULTS.copy()
        self.warning = ""
        try:
            config = json.loads(self.path.read_text(encoding="utf8"))
            if not isinstance(config, dict):
                raise ValueError
            for command, text in config.items():
                if command in keys:
                    if not isinstance(text, str) or (
                        text and not QKeySequence(text).toString()
                    ):
                        raise ValueError
                    keys[command] = QKeySequence(text).toString()
            if validate(keys, self.names):
                raise ValueError
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.warning = "无法读取快捷键设置，已使用默认值。可在首选项中重新保存。"
            keys = DEFAULTS.copy()
        self.apply(keys)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Shortcut:
            focus = QApplication.focusWidget()
            if isinstance(
                focus, (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit)
            ):
                return True
        return False

    def apply(self, keys):
        from cut_ui import sync_hints

        self.keys = keys.copy()
        w = self.w
        for k, action in self.actions.items():
            action.setShortcut(QKeySequence(keys[k]))
            action.setToolTip(tip(action))
        w.linkKeys.setToolTip(
            tip(w.linkKeys, "跨属性选择、平移、复制和删除同一时刻的关键帧")
        )
        w.view.button.setToolTip(tip(w.importAction, "导入素材"))
        w.importButton.setToolTip(w.view.button.toolTip())
        w.frameButton.setToolTip(tip(w.frameAction, "裁剪与翻转"))
        w.fadeButton.setToolTip(
            tip(w.fadeAction, "单选设置淡入淡出，双选跨轨重叠片段设置交叉淡化")
        )
        w.timeButton.setToolTip(tip(w.timeAction, "倒放、插入定格、三点曲线变速"))
        sync_hints(w)

    def save(self, keys):
        overrides = {k: v for k, v in keys.items() if v != DEFAULTS[k]}
        data = json.dumps(overrides, indent=2).encode("utf8")
        f = QSaveFile(str(self.path))
        if (
            not f.open(QIODevice.WriteOnly)
            or f.write(data) != len(data)
            or not f.commit()
        ):
            raise OSError(f.errorString())
        self.warning = ""
        self.apply(keys)
        self.w.refresh()
        self.w.note("快捷键已保存")


class Recorder(QKeySequenceEdit):
    def event(self, event):
        if event.type() == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.window().reject()
            return True
        if event.type() in (QEvent.FocusIn, QEvent.FocusOut):
            field = self.findChild(QLineEdit)
            field.setProperty("recording", event.type() == QEvent.FocusIn)
            field.style().unpolish(field)
            field.style().polish(field)
        return super().event(event)


class ShortcutDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("首选项 · 快捷键")
        self.setObjectName("shortcuts")
        self.setMinimumSize(570, 350)
        self.resize(690, 548)
        self.registry = w.shortcuts
        self.draft = self.registry.keys.copy()
        self.items = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.search = QLineEdit()
        self.search.addAction(theme.icon("search"), QLineEdit.LeadingPosition)
        self.search.setPlaceholderText("搜索命令、类别或按键…")
        self.search.setAccessibleName("搜索快捷键")
        top.addWidget(self.search)
        self.count = QLabel()
        self.count.setObjectName("muted")
        top.addWidget(self.count)
        self.table = QTreeWidget()
        self.table.setAccessibleName("快捷键列表")
        self.table.setHeaderLabels(["类别", "命令", "快捷键", "生效范围"])
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(True)
        self.table.header().setStretchLastSection(False)
        for col, width in ((0, 104), (2, 168), (3, 100)):
            self.table.setColumnWidth(col, width)
        self.table.header().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        for group, commands in GROUPS.items():
            for k in commands:
                action = self.registry.actions[k]
                scope = (
                    "时间轴"
                    if action.shortcutContext() == Qt.WidgetShortcut
                    else "工作区"
                )
                self.add_row(k, group, scope)
        for k, (scope, _, _) in LOCAL.items():
            self.add_row(k, "局部操作", scope)

        row = QHBoxLayout()
        layout.addLayout(row)
        self.label = QLabel()
        self.label.setObjectName("section")
        row.addWidget(self.label, 1)
        self.record = Recorder()
        self.record.setMaximumSequenceLength(1)
        self.record.setFixedWidth(196)
        self.label.setBuddy(self.record)
        row.addWidget(self.record)

        def button(line, name, callback):
            b = QPushButton(name)
            b.setAutoDefault(False)
            b.clicked.connect(callback)
            line.addWidget(b)
            return b

        self.clear = button(row, "清除", lambda: self.change(""))
        self.reset = button(
            row, "恢复默认", lambda: self.change(DEFAULTS[self.current()])
        )
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(38)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.reset_all = button(footer, "全部恢复默认", self.restore)
        footer.addStretch()
        button(footer, "取消", self.reject)
        self.save = button(footer, "保存", self.submit)
        self.save.setObjectName("primary")
        self.table.currentItemChanged.connect(self.sync)
        self.table.itemActivated.connect(lambda *_: self.record.setFocus())
        self.record.keySequenceChanged.connect(lambda seq: self.change(seq.toString()))
        self.search.textChanged.connect(self.filter_rows)
        self.search.returnPressed.connect(self.edit_first)
        self.filter_rows()
        self.search.setFocus()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.table.currentItem():
            self.table.scrollToItem(self.table.currentItem())

    def add_row(self, k, group, scope):
        name = self.registry.names[k]
        item = QTreeWidgetItem(self.table, [group, name, "", scope])
        item.setData(0, Qt.UserRole, k)
        item.setToolTip(1, name)
        item.setForeground(0, QColor(theme.MUTED))
        item.setForeground(3, QColor(theme.MUTED))
        self.items[k] = item
        self.update_row(k)

    def update_row(self, k):
        item = self.items[k]
        item.setText(2, self.draft[k] or "未设置")
        item.setForeground(2, QColor(theme.VALUE if self.draft[k] else theme.MUTED))
        item.setToolTip(2, "默认按键  " + DEFAULTS[k])

    def current(self):
        item = self.table.currentItem()
        return item.data(0, Qt.UserRole) if item else None

    def filter_rows(self):
        query = self.search.text().strip().casefold().replace("delete", "del")
        visible = []
        for k, item in self.items.items():
            show = any(
                query in value.casefold()
                for value in (*(item.text(col) for col in range(4)), DEFAULTS[k])
            )
            item.setHidden(not show)
            if show:
                visible.append(item)
        self.count.setText(f"{len(visible)} 项")
        if self.table.currentItem() not in visible:
            self.table.setCurrentItem(visible[0] if visible else None)
        if visible:
            self.table.scrollToItem(self.table.currentItem())
        self.sync()

    def edit_first(self):
        if self.current():
            self.record.setFocus()

    def sync(self):
        k = self.current()
        name = self.registry.names[k] if k else "没有匹配的命令"
        self.label.setText(name)
        self.record.setAccessibleName(name + "的快捷键")
        self.record.setEnabled(bool(k))
        self.record.blockSignals(True)
        self.record.setKeySequence(QKeySequence(self.draft.get(k, "")))
        self.record.findChild(QLineEdit).setPlaceholderText("按下新快捷键" if k else "")
        self.record.blockSignals(False)
        self.clear.setEnabled(bool(k and self.draft[k]))
        self.reset.setEnabled(bool(k and self.draft[k] != DEFAULTS[k]))
        self.reset_all.setEnabled(self.draft != DEFAULTS)
        error = validate(self.draft, self.registry.names)
        self.save.setEnabled(
            not error
            and (self.draft != self.registry.keys or bool(self.registry.warning))
        )
        info = (
            "双击命令或选中后按 Enter 录入新按键。默认按键  " + DEFAULTS[k]
            if k
            else "请换个关键词，或清空搜索框查看全部命令。"
        )
        self.message(
            error or self.registry.warning or info, bool(error or self.registry.warning)
        )

    def message(self, text, warning=True):
        self.status.setStyleSheet(f"color: {theme.WARN if warning else theme.MUTED}")
        self.status.setText(text)

    def change(self, text):
        k = self.current()
        if k:
            self.draft[k] = text
            self.update_row(k)
            self.sync()

    def restore(self):
        self.draft = DEFAULTS.copy()
        for k in self.items:
            self.update_row(k)
        self.filter_rows()

    def submit(self):
        if not self.save.isEnabled():
            return
        try:
            self.registry.save(self.draft)
        except OSError as exc:
            self.message(f"无法保存快捷键，请检查设置目录权限。{exc}")
            return
        self.accept()

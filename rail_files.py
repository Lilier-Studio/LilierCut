"""File and folder selection inside a tool, including editable absolute paths."""

from pathlib import Path
from PySide6.QtCore import QDir
from PySide6.QtWidgets import QFileSystemModel, QTreeView, QLineEdit, QAbstractItemView
from ai_ui import button, text
from tool_rail import Form


class FileStep(Form):
    def __init__(self, owner, title, callback, suffix="", *, save=False, initial=""):
        super().__init__(owner)
        self.owner, self.callback = owner, callback
        self.suffix, self.save = suffix, save
        self.form.addWidget(text(title, "section"))
        self.model = QFileSystemModel(self)
        self.model.setReadOnly(True)
        flags = QDir.AllDirs | QDir.Drives | QDir.NoDotAndDotDot
        if suffix:
            flags |= QDir.Files
            self.model.setNameFilters(
                ["*" + s for s in (suffix if isinstance(suffix, tuple) else (suffix,))]
            )
            self.model.setNameFilterDisables(False)
        self.model.setFilter(flags)
        self.model.setRootPath("")
        self.tree = QTreeView()
        self.tree.setModel(self.model)
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName(title)
        self.tree.setIndentation(12)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setMinimumHeight(116)
        self.tree.setUniformRowHeights(True)
        for col in range(1, self.model.columnCount()):
            self.tree.hideColumn(col)
        self.form.addWidget(self.tree, 1)
        self.path = QLineEdit(initial)
        self.path.setAccessibleName("完整路径")
        self.path.setPlaceholderText(
            "选择文件夹，输入文件名" if save else "从上方选择或粘贴完整路径"
        )
        self.outer.insertWidget(1, self.path)
        self.tree.selectionModel().currentChanged.connect(self.select)
        self.applyBtn = button("另存" if save else "选用", self.submit, True)
        self.footer()
        self.path.returnPressed.connect(self.submit)

    def select(self, index, previous):
        if not index.isValid():
            return
        path = Path(self.model.filePath(index))
        if self.model.isDir(index) and self.save:
            existing = Path(self.path.text())
            path = path / (
                existing.name if existing.suffix.lower() == self.suffix else "字幕.srt"
            )
        self.path.setText(str(path))

    def submit(self):
        path = Path(self.path.text().strip().strip('"'))
        if not path.is_absolute():
            self.status.setText("请选择或输入完整路径。")
            return
        if self.save and path.suffix.lower() != self.suffix:
            path = Path(str(path) + self.suffix)
        if self.suffix:
            if not str(path).lower().endswith(self.suffix) or (
                not self.save and not path.is_file()
            ):
                self.status.setText(
                    "请选择支持的媒体文件。"
                    if isinstance(self.suffix, tuple)
                    else f"请选择 {self.suffix} 文件。"
                )
                return
            if self.save and (not path.parent.is_dir() or path.exists()):
                self.status.setText("文件已存在或目录无效，请修改路径。")
                return
        elif not path.is_dir():
            self.status.setText("请选择有效文件夹。")
            return
        self.owner.pop()
        self.callback(str(path))

    def reject(self):
        self.owner.pop()

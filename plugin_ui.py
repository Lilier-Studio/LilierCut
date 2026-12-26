"""Read-only inventory and explicit, session-local AEX testing."""

import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QIODevice, QProcess, QSaveFile, Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

import aex_host
from ai_ui import button, text
from frame_host import FrameHost
from plugin_probe import MAX_FILES, continuum_directory
from workspace import Check


class PluginCheck(QDialog):
    def __init__(self, w, digest=None):
        super().__init__(w)
        self.setWindowTitle("插件检查与原生宿主")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setObjectName("aiEditor")
        self.resize(920, 580)
        self.settings = w.settings
        self.cache = w.root / "plugin-reports"
        self.process = None
        self.testing = False
        self.host = FrameHost(self)
        self.host.described.connect(self.describe)
        self.host.rendered.connect(self.verify_frame)
        self.host.failed.connect(self.host_failed)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(
            lambda: self.cancel(
                "插件试算超时，已停止"
                if self.testing
                else "检查超时，保留上次结果。请缩小目录范围。"
            )
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(8)
        layout.addWidget(
            text("搜索目录   ·   每次只搜索选中的目录及其子目录", "section")
        )
        self.paths = QListWidget()
        self.paths.setAccessibleName("插件目录")
        self.paths.setMaximumHeight(74)
        layout.addWidget(self.paths)
        row = QHBoxLayout()
        self.add = button("添加目录…", self.choose)
        self.bccFolder = continuum_directory()
        self.bcc = button("查找 BCC", self.open_bcc)
        self.bcc.setVisible(self.bccFolder is not None)
        self.bcc.setToolTip(
            f"添加或切换到本机 Boris FX Continuum 目录，优先显示缓存结果\n{self.bccFolder}"
        )
        self.remove = button("移出列表", self.forget)
        self.remove.setToolTip("移除目录和本机检查记录，保留插件文件")
        self.paths.currentRowChanged.connect(self.selected)
        self.auto = Check("打开时重新搜索")
        self.auto.setToolTip(
            "默认显示本机上次搜索结果。勾选后，打开窗口时重新检查当前目录。"
        )
        self.run = button("搜索当前目录", self.scan, True)
        self.stop = button("取消搜索", lambda: self.cancel("已取消搜索"))
        for obj in (self.add, self.bcc, self.remove, self.auto):
            row.addWidget(obj)
        row.addStretch()
        row.addWidget(self.stop)
        row.addWidget(self.run)
        layout.addLayout(row)
        filters = QHBoxLayout()
        layout.addLayout(filters)
        self.search = QLineEdit()
        self.search.setPlaceholderText("筛选文件名、子目录或扩展名…")
        self.search.setAccessibleName("筛选当前搜索结果")
        from workspace import button as tool_button

        self.clearFilter = tool_button("close", "清除筛选", self.search.clear)
        self.clearFilter.setFixedSize(26, 26)
        self.clearFilter.setEnabled(False)
        self.search.textChanged.connect(
            lambda value: self.clearFilter.setEnabled(bool(value))
        )
        self.search.textChanged.connect(self.filter_results)
        filters.addWidget(self.search, 1)
        filters.addWidget(self.clearFilter)
        self.count = text("尚未搜索", "section")
        self.count.setWordWrap(False)
        self.count.setMinimumWidth(126)
        self.count.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        filters.addWidget(self.count)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(True)
        self.table.setAccessibleName("候选文件检查结果")
        self.table.setHeaderLabels(
            ["文件", "类型提示", "架构", "PiPL", "检查结果", "所在子目录"]
        )
        for col, width in enumerate((196, 116, 60, 56, 216)):
            self.table.setColumnWidth(col, width)
        self.table.currentItemChanged.connect(self.detail)
        layout.addWidget(self.table, 1)
        self.info = text(
            "选中结果可查看路径和 SHA-256。PiPL 仅表示发现同名资源类型，不能证明兼容。"
        )
        self.info.setTextFormat(Qt.PlainText)
        self.info.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
        )
        self.info.setMinimumHeight(42)
        self.info.setMaximumHeight(76)
        layout.addWidget(self.info)
        self.status = text(
            "尚未检查。没有发现 PiPL 也不能判定无效。候选文件不会加入效果菜单。"
        )
        self.status.setTextFormat(Qt.PlainText)
        self.scopeHint = text(
            "当前目录没有 BCC。点击「查找 BCC」切换到本机 Continuum 目录。"
        )
        self.scopeHint.hide()
        layout.addWidget(self.scopeHint)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        self.selftest = button("内置模块自检", self.start_test)
        self.selftest.setToolTip(
            "仅运行利莉尔自有双输入测试模块，不使用候选文件或工程素材"
        )
        footer.addWidget(self.selftest)
        self.bridge = button("Adobe 外部宿主…", self.open_host)
        self.bridge.setToolTip(
            "生成所选画面的交接文件，在 AE 或 Premiere 中选择已安装的效果"
        )
        footer.addWidget(self.bridge)
        footer.addWidget(text("搜索只读 · 原生试用支持部分 x64 AEX"), 1)
        self.native = button("原生试用…", self.try_native, True)
        self.native.setToolTip(
            "选中 x64 AEX，确认后在独立进程试算三帧。无需启动 Adobe 软件。"
        )
        footer.addWidget(self.native)
        footer.addWidget(button("关闭", self.reject))
        layout.addLayout(footer)
        roots = self.settings.value("probe/roots", [], type=list)
        for root in roots[:16]:
            if isinstance(root, str):
                self.paths.addItem(root)
        self.auto.setChecked(self.settings.value("probe/auto", False, type=bool))
        self.auto.toggled.connect(self.persist)
        if self.paths.count():
            self.paths.setCurrentRow(
                min(
                    max(0, self.settings.value("probe/row", 0, type=int)),
                    self.paths.count() - 1,
                )
            )
        if digest:
            previous = self.settings.value("probe/aex/" + digest, "")
            if previous in self.roots():
                self.paths.setCurrentRow(self.roots().index(previous))
            for i in range(self.table.topLevelItemCount()):
                item = self.table.topLevelItem(i)
                if item.data(0, Qt.UserRole + 1) == digest:
                    self.table.setCurrentItem(item)
                    self.table.scrollToItem(item)
                    self.native.setFocus()
                    break
        self.buttons()
        if self.auto.isChecked() and self.paths.count():
            QTimer.singleShot(0, self, self.scan)

    def roots(self):
        return [self.paths.item(i).text() for i in range(self.paths.count())]

    def persist(self):
        self.settings.setValue("probe/roots", self.roots())
        self.settings.setValue("probe/auto", self.auto.isChecked())
        self.settings.setValue("probe/row", self.paths.currentRow())
        self.settings.sync()

    def buttons(self):
        idle = self.process is None and self.host.process is None
        self.selftest.setEnabled(idle)
        self.bridge.setEnabled(idle)
        item = self.table.currentItem()
        self.native.setEnabled(
            bool(
                idle
                and item
                and item.text(0).lower().endswith(".aex")
                and item.text(2) == "x64"
                and item.data(0, Qt.UserRole + 1)
            )
        )
        self.paths.setEnabled(idle)
        self.stop.setText(
            "取消试算"
            if self.testing
            else "取消自检"
            if self.host.process
            else "取消搜索"
        )
        self.add.setEnabled(idle and self.paths.count() < 16)
        self.bcc.setEnabled(idle)
        self.remove.setEnabled(idle and self.paths.currentRow() >= 0)
        self.run.setEnabled(idle and self.paths.currentRow() >= 0)
        self.stop.setVisible(not idle)
        self.run.setVisible(idle)

    def open_bcc(self):
        folder = self.bccFolder
        if not folder or not folder.is_dir():
            self.status.setText(
                "未找到 Continuum 目录，请用「添加目录」选择实际安装位置。"
            )
            return
        roots = list(map(Path, self.roots()))
        if folder not in roots:
            if len(roots) >= 16:
                self.status.setText("已添加 16 个目录，请先移出一个目录。")
                return
            self.paths.addItem(str(folder))
            roots.append(folder)
        self.paths.setCurrentRow(roots.index(folder))
        self.search.clear()
        self.scopeHint.hide()
        if not self.table.topLevelItemCount():
            self.scan()
        self.search.setFocus()

    def choose(self):
        root = QFileDialog.getExistingDirectory(
            self,
            "选择安装目录或插件文件夹（含子目录）",
            "",
            QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks,
        )
        if root and Path(root) in map(Path, self.roots()):
            self.paths.setCurrentRow(list(map(Path, self.roots())).index(Path(root)))
        elif root:
            self.paths.addItem(str(Path(root)))
            self.paths.setCurrentRow(self.paths.count() - 1)

    def forget(self):
        if self.paths.currentRow() >= 0:
            try:
                self.report_path().unlink(missing_ok=True)
            except OSError:
                self.status.setText("无法移除本机检查记录，请检查目录权限")
                return
            self.paths.takeItem(self.paths.currentRow())
            self.dirty()

    def selected(self, *_):
        if self.process is None:
            self.dirty()

    def dirty(self):
        self.scopeHint.hide()
        self.persist()
        self.table.clear()
        self.search.clear()
        self.count.setText("尚未搜索")
        self.info.setText("选中结果可查看路径和 SHA-256。PiPL 只能作为线索。")
        self.status.setToolTip("")
        self.status.setText("搜索结果会保存在本机。安装或移除插件后，请重新搜索。")
        self.run.setText("搜索当前目录")
        self.restore_report()
        self.buttons()

    def report_path(self):
        root = self.paths.currentItem().text()
        return self.cache / (hashlib.sha256(root.encode("utf-8")).hexdigest() + ".json")

    def restore_report(self):
        if self.paths.currentItem() is None:
            return
        try:
            path = self.report_path()
            if path.stat().st_size > 32 * 1024**2:
                raise ValueError
            data = json.loads(path.read_bytes())
            if data["version"] != 1 or data["root"] != self.paths.currentItem().text():
                raise ValueError
            stamp = datetime.fromisoformat(data["time"])
            self.show_report(data["report"], stamp)
        except FileNotFoundError:
            pass
        except (
            OSError,
            KeyError,
            TypeError,
            ValueError,
            RecursionError,
            OverflowError,
        ):
            self.status.setText("无法读取本机记录，请重新搜索当前目录")

    def save_report(self, report):
        self.cache.mkdir(exist_ok=True)
        data = {
            "version": 1,
            "root": self.paths.currentItem().text(),
            "time": datetime.now().isoformat(),
            "report": report,
        }
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        out = QSaveFile(str(self.report_path()))
        if (
            len(raw) > 32 * 1024**2
            or not out.open(QIODevice.WriteOnly)
            or out.write(raw) != len(raw)
            or not out.commit()
        ):
            raise OSError("无法保存检查记录")

    def failed_trial(self, item, digest, message):
        self.lastStatus = message
        item.setText(4, "上次试算失败")
        item.setToolTip(4, message)
        self.status.setText(message)
        self.settings.setValue("probe/failure/" + digest, message[:250])

    def try_native(self):
        item = self.table.currentItem()
        if not item or not self.native.isEnabled():
            return
        path = Path(item.data(0, Qt.UserRole).split("\n")[0])
        digest = item.data(0, Qt.UserRole + 1)
        known = aex_host.active({"sha256": digest})
        if known and path == known.path:
            self.edit_native(known)
            return
        ask = QMessageBox(
            QMessageBox.Warning,
            "允许本次运行 AEX？",
            f"{path}\n\nSHA-256  {digest}\n\n插件将在独立进程中以当前用户权限执行，可以访问本机文件。只运行你信任的插件。关闭编辑器后授权失效。",
            QMessageBox.Ok | QMessageBox.Cancel,
            self,
        )
        ask.setTextFormat(Qt.PlainText)
        ask.button(QMessageBox.Ok).setText("信任并试算")
        ask.setDefaultButton(QMessageBox.Cancel)
        if ask.exec() != QMessageBox.Ok:
            return
        try:
            args = aex_host.probe(path, digest)
        except (ValueError, OSError) as exc:
            self.failed_trial(item, digest, str(exc) or "无法读取插件，请重新搜索")
            return
        self.testing = True
        root = self.paths.currentItem().text()
        self.process = p = QProcess(self)
        self.buttons()
        self.status.setText(f"{path.name} · 正在独立进程中试算三帧…")

        def finished(code, *_):
            if self.process is not p:
                return
            self.process = None
            self.timer.stop()
            self.testing = False
            self.buttons()
            p.deleteLater()
            try:
                plugin = aex_host.finish(
                    path, digest, code, bytes(p.readAllStandardError())
                )
            except (ValueError, OSError) as exc:
                self.failed_trial(item, digest, str(exc))
                return
            self.settings.remove("probe/failure/" + digest)
            item.setToolTip(4, "")
            self.settings.setValue("probe/aex/" + digest, root)
            self.settings.sync()
            item.setText(
                4, "本次已试算 · " + ("转场" if plugin.transition else "单片段")
            )
            self.edit_native(plugin)

        p.finished.connect(finished)
        p.errorOccurred.connect(
            lambda err: finished(1) if err == QProcess.FailedToStart else None
        )
        self.timer.start(30000)
        p.start(args[0], args[1:])

    def edit_native(self, plugin):
        from aex_ui import AexDialog

        w = self.parentWidget()
        if w.playing or aex_host.extended(w.d):
            w.seek(w.f)
        required = 2 if plugin.transition else 1
        if len(w.selection()) != required:
            hint = (
                "按 Ctrl 选同轨相接的两个片段"
                if plugin.transition
                else "单选一个视频、图片或复合片段"
            )
            self.status.setText(
                f"{plugin.path.name} · 试算完成。请{hint}，再打开原生试用。"
            )
            return
        dialog = AexDialog(w, plugin)
        self.accept()
        dialog.open()

    def open_host(self):
        from adobe_ui import HostDialog

        item = self.table.currentItem()
        hint = item.data(0, Qt.UserRole).split("\n")[0] if item else ""
        dialog = HostDialog(self.parentWidget(), hint)
        self.accept()
        dialog.open()

    def scan(self):
        if self.process is not None or not self.run.isEnabled():
            return
        self.process = p = QProcess(self)
        self.buttons()
        self.status.setText("正在搜索选中目录和子目录…")
        self.status.setToolTip("")
        self.progress_data = bytearray()
        p.readyReadStandardError.connect(lambda: self.progress(p))
        p.finished.connect(lambda code, status: self.finish(p, code, status))
        p.errorOccurred.connect(
            lambda err: (
                self.cancel("无法启动检查进程")
                if err == QProcess.FailedToStart and self.process is p
                else None
            )
        )
        self.timer.start(120000)
        p.start(
            sys.executable,
            ["--plugin-probe"]
            if getattr(sys, "frozen", False)
            else ["-I", "-S", "-B", str(Path(__file__).with_name("plugin_probe.py"))],
        )
        p.write(json.dumps([self.paths.currentItem().text()]).encode())
        p.closeWriteChannel()

    def folder(self, item, path):
        parent = str(path.parent.relative_to(Path(self.paths.currentItem().text())))
        item.setText(5, parent if parent != "." else "当前目录")
        item.setToolTip(5, str(path.parent))
        item.setToolTip(0, path.name)

    def progress(self, p):
        if self.process is not p:
            return
        self.progress_data.extend(bytes(p.readAllStandardError()))
        while b"\n" in self.progress_data:
            line, _, self.progress_data = self.progress_data.partition(b"\n")
            try:
                report = json.loads(line)
            except (ValueError, TypeError):
                continue
            if not isinstance(report, dict):
                continue
            if "paths" in report:
                rows = []
                for file in report["paths"]:
                    path = Path(file)
                    item = QTreeWidgetItem([path.name, path.suffix, "—", "—", "待检查"])
                    item.setData(0, Qt.UserRole, file + "\n正在读取文件信息…")
                    self.folder(item, path)
                    rows.append(item)
                self.table.clear()
                self.table.addTopLevelItems(rows)
                self.filter_results()
                self.status.setText(
                    f"已搜索 {report['directories']} 个目录 · 正在检查 {len(rows)} 个文件…"
                )
            elif "done" in report:
                self.status.setText(
                    f"正在检查文件信息和指纹   {report['done']} / {report['total']}   ·   可先筛选结果"
                )

    def filter_results(self, *_):
        term = self.search.text().strip().casefold()
        is_bcc = term.startswith("bcc")
        visible = 0
        total = self.table.topLevelItemCount()
        for i in range(total):
            item = self.table.topLevelItem(i)
            path = item.data(0, Qt.UserRole).split("\n")[0].casefold()
            hit = (
                term in path
                or term in item.text(1).casefold()
                or (
                    is_bcc
                    and "continuum plug-ins" in path
                    and path.endswith(".aex")
                    and term[3:].lstrip(" +").replace(" ", "")
                    in item.text(0).casefold().replace(" ", "")
                )
            )
            item.setHidden(not hit)
            visible += hit
        self.count.setText(f"显示 {visible} / {total} 项")
        self.scopeHint.setVisible(
            bool(
                is_bcc
                and not visible
                and self.bccFolder
                and (
                    not self.paths.currentItem()
                    or Path(self.paths.currentItem().text()) != self.bccFolder
                )
            )
        )
        if self.table.currentItem() and self.table.currentItem().isHidden():
            self.table.setCurrentItem(None)

    def start_test(self):
        if self.process or self.host.process:
            return
        self.status.setText("正在启动独立宿主… 只使用自有测试模块和合成帧。")
        self.host.start()
        self.buttons()

    def describe(self, descriptor):
        self.status.setText(
            f"{descriptor['id']} · 正在核对首帧、中间帧、末帧及反向参数…"
        )
        self.frame = 0
        self.run_frame()

    def run_frame(self):
        a = bytes([200, 0, 0, 200]) * 4096
        b = bytes([0, 0, 100, 100]) * 4096
        self.host.render(a, b, 64, 64, self.frame % 3, 3, self.frame == 3)

    def verify_frame(self, pixels):
        expected = (
            (200, 0, 0, 200),
            (100, 0, 50, 150),
            (0, 0, 100, 100),
            (0, 0, 100, 100),
        )
        if pixels != bytes(expected[self.frame]) * 4096:
            self.host.stop()
            self.host_failed("自检像素不符，未启用任何插件")
            return
        self.frame += 1
        if self.frame < len(expected):
            self.run_frame()
            return
        self.host.stop()
        self.buttons()
        self.status.setText(
            "宿主自检通过 · 自有双输入 RGBA 4/4 帧一致 · 不代表 PR / AE 插件兼容"
        )

    def host_failed(self, message):
        self.buttons()
        self.status.setText(message)

    def cancel(self, message):
        if self.host.process is not None:
            self.host.stop()
            message = "宿主自检已取消，未加载候选文件"
        self.timer.stop()
        p, self.process = self.process, None
        if p is not None:
            p.kill()
            p.waitForFinished(500)
            p.deleteLater()
            if self.testing:
                self.testing = False
                if message and "超时" not in message:
                    message = "已取消试算，时间轴未更改"
            elif message:
                self.dirty()
                message += " · " + self.status.text()
        self.buttons()
        self.status.setText(message)

    def finish(self, p, code, status):
        if self.process is not p:
            return
        self.timer.stop()
        self.process = None
        p.deleteLater()
        self.buttons()
        if code or status != QProcess.NormalExit:
            self.restore_report()
            self.status.setText("检查进程异常结束，保留上次结果")
            return
        try:
            report = json.loads(bytes(p.readAllStandardOutput()))
            if not report["directories"] and report["warnings"]:
                self.restore_report()
                self.status.setText("目录不可访问，请检查路径和权限。")
                self.status.setToolTip("\n".join(report["warnings"]))
                return
            self.show_report(report)
        except (KeyError, TypeError, ValueError):
            self.restore_report()
            self.status.setText("无法读取检查结果，保留上次结果")
            return
        try:
            self.save_report(report)
        except OSError:
            self.status.setText(self.status.text() + " · 未能保存本机记录")

    def show_report(self, report, stamp=None):
        from collections import Counter

        if not isinstance(report["items"], list) or len(report["items"]) > MAX_FILES:
            raise ValueError
        rows = []
        seen = set()
        current = self.table.currentItem()
        selected = current.data(0, Qt.UserRole).split("\n")[0] if current else None
        match = None
        for row in report["items"]:
            if not all(
                isinstance(row[k], str)
                for k in ("path", "hash", "family", "arch", "status")
            ):
                raise ValueError
            path = Path(row["path"])
            sha = row["hash"]
            detail = row["status"]
            if detail in ("需 AE 验证", "未验证 · 可原生试用") and row["arch"] == "x64":
                detail = "未试算 · 兼容性未知"
            failure = (
                self.settings.value("probe/failure/" + sha, "", type=str)
                if sha and path.suffix.lower() == ".aex"
                else ""
            )
            if failure:
                detail = "上次试算失败"
            plugin = aex_host.active({"sha256": sha})
            if plugin and path == plugin.path:
                detail = "本次已试算 · " + ("转场" if plugin.transition else "单片段")
            if sha and sha in seen:
                detail = "重复文件 · " + detail
            seen.add(sha)
            item = QTreeWidgetItem(
                [
                    path.name,
                    row["family"],
                    row["arch"],
                    "发现" if row["pipl"] else "—",
                    detail,
                ]
            )
            item.setData(0, Qt.UserRole, f"{path}\nSHA-256: {sha or '未计算'}")
            item.setData(0, Qt.UserRole + 1, sha)
            if failure:
                item.setToolTip(4, failure)
            self.folder(item, path)
            rows.append(item)
            if str(path) == selected:
                match = item
        counts = Counter(Path(row["path"]).suffix.lower() for row in report["items"])
        message = f"搜索了 {report['directories']} 个目录   ·   PRM {counts['.prm']}   AEX {counts['.aex']}   OFX {counts['.ofx']}   DLL {counts['.dll']}   ·   未加载插件"
        if not rows:
            message = f"搜索了 {report['directories']} 个目录 · 没有找到候选文件"
        if report.get("omitted"):
            message += f" · 跳过 {report['omitted']} 个开发目录"
        if report["limited"]:
            message += " · 达到上限，仅显示部分结果"
        if report["warnings"]:
            message += f" · {len(report['warnings'])} 项警告（悬停查看）"
        warnings = "\n".join(report["warnings"])
        self.table.clear()
        self.table.addTopLevelItems(rows)
        self.filter_results()
        if match is not None and not match.isHidden():
            self.table.setCurrentItem(match)
        self.run.setText("重新搜索当前目录")
        if stamp:
            message = f"上次搜索 {stamp:%Y-%m-%d %H:%M} · 未重新检查   |   " + message
        self.status.setText(message)
        self.status.setToolTip(warnings)

    def detail(self, item):
        self.buttons()
        suffix = Path(item.text(0)).suffix.lower() if item else ""
        self.bridge.setObjectName("primary" if suffix == ".prm" else "")
        self.bridge.style().unpolish(self.bridge)
        self.bridge.style().polish(self.bridge)
        self.bridge.setText(
            {".aex": "交给 After Effects…", ".prm": "交给 Premiere Pro…"}.get(
                suffix, "Adobe 外部宿主…"
            )
        )
        self.info.setToolTip(item.data(0, Qt.UserRole).split("\n")[0] if item else "")
        self.info.setText(
            item.data(0, Qt.UserRole) if item else "请选择候选文件查看路径与指纹。"
        )
        if item and item.toolTip(4):
            self.status.setText(item.toolTip(4))
        elif (
            self.process is None
            and getattr(self, "lastStatus", "") == self.status.text()
        ):
            self.status.setText("选中插件后可试算，搜索结果不代表兼容。")
        self.lastStatus = item.toolTip(4) if item else ""

    def done(self, result):
        self.cancel("")
        super().done(result)

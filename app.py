import json, sys, tempfile, uuid, os, shutil
from pathlib import Path

if __name__ == "__main__" and getattr(sys, "frozen", False):
    # Keep the portable tools visible to Qt, subprocesses and frame workers,
    # even when launched via a shortcut with an unrelated working directory.
    exe_dir = Path(sys.executable).parent
    if all((exe_dir / name).is_file() for name in ("ffmpeg.exe", "ffprobe.exe")):
        paths = os.environ.get("PATH", "").split(os.pathsep)
        os.environ["PATH"] = os.pathsep.join(
            [str(exe_dir)] + [p for p in paths if p and p != str(exe_dir)]
        )

if __name__ == "__main__" and sys.argv[1:] in (["--plugin-probe"], ["--frame-worker"]):
    from worker_stdio import run

    try:
        run(sys.argv[1])
    except (ValueError, OSError, RecursionError):
        sys.exit(2)
    sys.exit(0)

import effects
import canvas
import retime
import transitions
# Windowed PyInstaller builds have no console streams. Keep diagnostic
# output local and only create a log for explicit self-test runs.
if __name__ == "__main__" and sys.stdout is None:
    log_path = (
        Path(tempfile.gettempdir()) / "lilier-selftest.log"
        if sys.argv[1:] == ["--self-test"]
        else os.devnull
    )
    sys.stdout = sys.stderr = open(log_path, "w", encoding="utf-8", buffering=1)
    if sys.argv[1:] == ["--self-test"]:
        import traceback

        def self_test_error(kind, value, tb):
            traceback.print_exception(kind, value, tb, file=sys.stderr)
            sys.stderr.flush()
            os._exit(1)

        sys.excepthook = self_test_error

from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMessageBox,
    QFileDialog,
    QDockWidget,
)
from PySide6.QtCore import (
    QTimer,
    Qt,
    QProcess,
    QSignalBlocker,
    QUrl,
    QSettings,
    QStandardPaths,
    QLockFile,
    Signal,
    QThreadPool,
)
from PySide6.QtGui import QImage
from shiboken6 import isValid
from launch_ui import VERSION

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Lilier Cut")
    app.setApplicationVersion(VERSION)
    app.setStyle("Fusion")
    if sys.argv[1:] != ["--self-test"]:
        from launch_ui import start

        splash = start()

from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink
from core import (
    CHANNELS,
    channels as clip_channels,
    COLOR_DEFAULTS,
    color_active,
    supports_attribute,
    ATTRIBUTE_LABELS,
    MAX_TRACKS,
    expand_selection,
    track_count,
    format_version,
    gaps,
    anchors,
    value_at,
    keyframes,
    copy_points,
    copy_bundle,
    grouped_frames,
    unpack,
    relink_all,
    export_args,
    graph_args,
    position,
    edit,
    command,
    save,
    check,
    duration,
    probe,
)
from preview import Preview, FrameCache, ScrubDecoder
from timeline import tc, EDGE, RULER
import workspace
import layers
import layer_ui
from proxies import Proxies


class Editor(QMainWindow):
    extracted = Signal(int, object, object)

    def __init__(self, root=None, *, nested=False, preset_root=None):
        super().__init__()
        self.nested = nested
        self.d = []
        self.i = 0
        self.f = 0
        self.clipboard_key = None
        self.attr_source = None
        self.keySet = set()
        self.keyOwner = None
        self.multi = set()
        self.activeTransition = None
        self.z = 2
        self.undo = []
        self.redo = []
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.ram = FrameCache()
        self.seek_id = 0
        self.currentKey = None
        self.waves = {}
        self.jobs = {}
        self.assets = []
        self.playing = False
        self.path = None
        self.saved = []
        self.version = None
        self.savedFormat = 3
        self.assistant = None
        self.root = Path(
            root or QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
        )
        self.root.mkdir(parents=True, exist_ok=True)
        self.preset_root = preset_root or self.root
        self.settings = QSettings(str(self.root / "layout.ini"), QSettings.IniFormat)
        self.backup = self.root / "recovery.lilier"
        self.lock = QLockFile(str(self.root / "recovery.lock"))
        if not self.lock.tryLock(0):
            self.backup = self.root / f"recovery-{os.getpid()}.lilier"
        self.autosave = QTimer(self)
        self.autosave.setSingleShot(True)
        self.autosave.timeout.connect(self.snapshot)
        self.proxies = Proxies(self)
        self.preview = Preview(self)
        self.player = QMediaPlayer()
        self.sound = QAudioOutput()
        self.sink = QVideoSink()
        self.player.setAudioOutput(self.sound)
        self.player.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self.video)
        self.player.mediaStatusChanged.connect(self.status)
        self.player.errorOccurred.connect(
            lambda *_: (
                self.finish(self.player.errorString())
                if self.playing and self.direct()
                else None
            )
        )
        self.preview.frame.connect(self.showFrame)
        self.preview.complete.connect(self.finish)
        self.preview.message.connect(self.note)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.still)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.reading = None
        self.decoder = ScrubDecoder()
        self.decoder_idle = QTimer(self)
        self.decoder_idle.setSingleShot(True)
        self.decoder_idle.timeout.connect(
            lambda: (
                self.pool.start(self.decoder.close) if self.reading is None else None
            )
        )
        self.extracted.connect(self.receive_window)
        self.wavequeue = []
        self.outpart = None
        self.nvenc = False
        workspace.build(self)
        QApplication.instance().screenRemoved.connect(self.recoverFloatingPanels)
        self.qsv = False
        for field in ("nvenc", "qsv"):
            self.job(
                field + "check",
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=s=320x180",
                    "-frames:v",
                    "1",
                    "-c:v",
                    "h264_" + field,
                    "-f",
                    "null",
                    "-",
                ],
                lambda _, name=field: setattr(self, name, True),
                lambda _: None,
            )
        self.cache_timer = QTimer(self)
        self.cache_timer.setSingleShot(True)
        self.cache_timer.timeout.connect(self.cache_stats)
        self.preview.changed.connect(self.cache_changed)
        self.cache_stats()
        self.refresh()
        self.stamp()
        if self.settings.contains("state"):
            self.loadLayout()

    def cache_changed(self):
        self.line.update(0, 0, self.line.width(), RULER)
        if not self.cache_timer.isActive():
            self.cache_timer.start(200)

    def cache_stats(self):
        self.cacheInfo.setText(
            f"RAM  {len(self.ram)} 帧  {self.ram.used / 2**20:.1f} / {self.ram.limit // 2**20} MiB"
            f"     DISK  {self.preview.total_size / 2**20:.1f} MiB"
        )

    def empty_hint(self):
        return (
            self.hint("import_media", "导入素材")
            + "   ·   "
            + self.hint("open", "打开工程")
        )

    def hint(self, command, text):
        key = self.shortcuts.keys[command]
        return f"{key} {text}" if key else text

    def note(self, msg):
        self.statusBar().showMessage(msg)

    def dock(self, name, widget, area):
        d = QDockWidget(name, self)
        d.setObjectName(name)
        d.setWidget(widget)
        self.addDockWidget(area, d)
        self.panels.addAction(d.toggleViewAction())
        return d

    def saveLayout(self):
        self.settings.setValue("state", self.saveState())
        self.settings.setValue("titleLayout", 2)
        self.settings.setValue("inspectorLayout", 1)
        self.settings.setValue("railLayout", 1)
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.sync()
        self.note("工作区布局已保存")

    def resetLayout(self):
        self.restoreState(self.defaultLayout)
        self.titlePanel.restore()
        self.effectPanel.restore()

    def loadLayout(self):
        if self.settings.contains("state"):
            self.restoreGeometry(self.settings.value("geometry"))
            self.restoreState(self.settings.value("state"))
            if not self.settings.contains("inspectorLayout"):
                # Qt cannot place docks that did not exist in a saved workspace.
                props = self.findChild(QDockWidget, "属性")
                for dock in (self.gradePanel.dock, self.transitionPanel.dock):
                    self.tabifyDockWidget(props, dock)
                    dock.show()
                if not props.isHidden() and not props.isFloating():
                    props.raise_()
            if not self.settings.contains("railLayout"):
                self.tabifyDockWidget(self.rail.right, self.rail.dock)
                self.rail.right.raise_()
            self.titlePanel.restore(self.settings.value("titleLayout", 0, type=int))
            self.effectPanel.restore()
            self.recoverFloatingPanels()
        else:
            self.note("尚未保存布局")

    def recoverFloatingPanels(self):
        screens = [screen.availableGeometry() for screen in QApplication.screens()]
        if not screens:
            return
        for dock in self.findChildren(QDockWidget):
            if not dock.isFloating():
                continue
            title = dock.frameGeometry()
            title.setHeight(28)
            if any(screen.intersected(title).width() >= 48 for screen in screens):
                continue
            bounds = self.screen().availableGeometry()
            dock.resize(dock.size().boundedTo(bounds.size()))
            dock.move(bounds.center() - dock.rect().center())

    def zoom(self, n):
        x = self.line.x(self.f)
        self.z = min(24, max(0.04, self.z * (1.4**n)))
        workspace.sync_zoom(self)
        self.line.updateRange()
        self.scroll.setValue(self.scroll.value() + self.line.x(self.f) - x)
        self.line.update()

    def fit(self):
        self.z = min(
            18, max(0.04, (self.line.width() - EDGE - 28) / max(1, duration(self.d)))
        )
        workspace.sync_zoom(self)
        self.line.updateRange()
        self.scroll.setValue(0)
        self.line.update()

    def changed(self):
        return self.d != self.saved

    def sync_channels(self, clip, selected=None):
        self.keyChannel = selected or self.keyChannel
        self.availableChannels = (
            {
                k: name
                for k, name in clip_channels(clip).items()
                if (
                    clip["audio"]
                    if k == "gain"
                    else clip["kind"] not in ("audio", "sound")
                )
            }
            if clip
            else {}
        )
        if self.keyChannel not in self.availableChannels:
            self.keyChannel = next(iter(self.availableChannels), "motion")

    def choose_channel(self, channel):
        if channel == self.keyChannel or channel not in self.availableChannels:
            return
        self.keyChannel = channel
        if self.keySet and not self.linkKeys.isChecked():
            self.select_keys()
        else:
            self.positionUI()
            self.line.update()
        if channel in COLOR_DEFAULTS:
            self.gradePanel.reveal(channel)
        elif channel.startswith("fx:"):
            self.effectPanel.reveal_channel(channel)

    def fill_channels(self, menu, keys=None):
        menu.clear()
        for key, name in self.availableChannels.items():
            if keys is not None and key not in keys:
                continue
            cmd = menu.addAction(
                name, lambda checked=False, k=key: self.choose_channel(k)
            )
            cmd.setCheckable(True)
            cmd.setChecked(key == self.keyChannel)

    def refresh(self):
        self.i = max(0, min(self.i, len(self.d) - 1))
        c = self.d[self.i] if self.d else None
        self.sync_channels(c)
        self.multi.intersection_update(range(len(self.d)))
        selected = self.selection()
        if self.activeTransition and not (
            len(selected) == 2
            and c.get(transitions.OUT, {}).get("id") == self.activeTransition
            and any(
                self.d[j].get(transitions.IN) == self.activeTransition for j in selected
            )
        ):
            self.activeTransition = None
        many = len(selected) > 1
        editable = bool(c) and not any(
            self.d[j]["track"] in self.line.locked for j in selected
        )
        if self.keyOwner is not c or many or not editable:
            self.keySet.clear()
            self.keyOwner = None
        layer_ui.sync(self, c, editable, many)
        self.maskStudio.setEnabled(self.matteAction.isEnabled() and c["kind"] != "null")
        self.openMasks.setEnabled(self.maskStudio.isEnabled())
        self.maskStudio.setText(
            f"蒙版与抠像 · {len(c['masks'])}…"
            if c and c.get("masks")
            else "蒙版与抠像…"
        )
        self.trackingAction.setEnabled(
            self.maskStudio.isEnabled() and c["kind"] in ("video", "image", "compound")
        )
        self.bindAction.setEnabled(self.matteAction.isEnabled())
        self.view.hover_fx = None
        can_transform = bool(
            editable and not many and c["kind"] not in ("audio", "sound")
        )
        self.guides.setEnabled(can_transform)
        self.view.update()
        for field, value in zip(self.pivot, c.get("pivot", [0, 0]) if c else [0, 0]):
            with QSignalBlocker(field):
                field.setValue(value)
            field.setEnabled(can_transform)
        self.copyAttrs.setEnabled(bool(c) and not many)
        self.pasteAttrs.setEnabled(
            bool(
                editable
                and self.attr_source
                and any(
                    supports_attribute(self.attr_source, k)
                    and all(supports_attribute(self.d[j], k) for j in selected)
                    for k in ATTRIBUTE_LABELS
                )
            )
        )
        self.linkKeys.setEnabled(editable and not many)
        self.selectKeysBtn.setEnabled(False)
        self.markKeyBtn.setEnabled(False)
        self.keyShift.setVisible(bool(self.keySet))
        self.keyClear.setVisible(bool(self.keySet))
        if self.keySet:
            self.keyShift.setText(f"平移 {self.key_description()}…")
            self.keyShift.setToolTip(self.key_scope_name() + " · 平移所选关键帧")
        count = track_count(self.d)
        self.trackInfo.setText(str(count))
        self.ratioInfo.setText(canvas.aspect(self.d))
        self.fpsInfo.setText(f"{canvas.rate(self.d)} fps")
        self.monitorHeader.formatInfo.setText(
            canvas.aspect(self.d) + f"     /     {canvas.rate(self.d)} fps"
        )
        self.timeAction.setEnabled(
            bool(
                editable
                and not many
                and c["kind"] in ("audio", "video")
                and not c.get("hold")
            )
        )
        self.timeButton.setText(
            "曲线变速…"
            if c and "ramp" in c
            else "恢复正放…"
            if c and c.get("reverse")
            else "时间调整…"
        )
        self.timeButton.setEnabled(self.timeAction.isEnabled())
        self.frameAction.setEnabled(
            bool(editable and not many and c["kind"] in ("image", "video"))
        )
        self.frameButton.setEnabled(self.frameAction.isEnabled())
        self.frameButton.setText("调整裁剪…" if c and "framing" in c else "裁剪与翻转…")
        self.gapAction.setEnabled(
            bool(editable and not many and next(gaps(self.d, c["track"]), None))
        )
        self.line.sync_marks()
        can_audio = bool(
            editable
            and selected
            and all(self.d[j]["audio"] and "group" not in self.d[j] for j in selected)
        )
        self.processAction.setEnabled(can_audio)
        self.stemAction.setEnabled(can_audio and not many)
        self.processButton.setEnabled(can_audio)
        self.processButton.setText(
            "调整音频…" if c and "audio_fx" in c else "音频处理…"
        )
        self.stemButton.setEnabled(self.stemAction.isEnabled())
        self.fadeAction.setEnabled(
            bool(
                editable
                and len(selected) in (1, 2)
                and all(
                    self.d[j]["audio"] and "group" not in self.d[j] for j in selected
                )
            )
        )
        self.fadeButton.setEnabled(self.fadeAction.isEnabled())
        self.fadeButton.setText(
            "交叉淡化…"
            if len(selected) == 2
            else "调整淡化…"
            if c and "fades" in c
            else "音频淡化…"
        )
        self.captionAction.setEnabled(
            not self.nested and (bool(self.d) or bool(canvas.lanes(self.d)))
        )
        self.rail.refresh()
        self.addTrack.setEnabled(count < MAX_TRACKS)
        self.removeTrack.setEnabled(self.canRemove(count - 1))
        self.detachBtn.setEnabled(
            editable and not many and c["kind"] == "video" and c["audio"]
        )
        groups = {self.d[j]["group"] for j in selected if "group" in self.d[j]}
        whole = len(groups) == 1 and all("group" in self.d[j] for j in selected)
        self.groupBtn.setEnabled(editable and many and not whole)
        self.ungroupBtn.setEnabled(editable and bool(groups))
        self.trimGroupBtn.setEnabled(editable and whole)
        self.cutAction.setEnabled(bool(editable and not many and not self.keySet))
        self.joinBtn.setEnabled(
            editable
            and not groups
            and len(selected) == 2
            and {self.d[j].get("part") for j in selected} == {"video", "audio"}
        )
        for j, action in enumerate(self.editBtns):
            action.setEnabled(
                editable
                and (not self.activeTransition or j == 2)
                and (not many or j in (1, 2, 3) or (whole and j == 0))
                and (not self.keySet or j == 2)
            )
        split = self.editBtns[0]
        split.setText("同步分割整组" if whole else "分割")
        split.setToolTip(workspace.tip(split))
        for obj in split.associatedObjects():
            if hasattr(obj, "defaultAction"):
                obj.setAccessibleName(split.text())
        delete = self.editBtns[2]
        magnetic = self.cutMode.currentData() == "magnetic"
        name = "删除所选关键帧" if self.keySet else ("磁性删除" if magnetic else "删除")
        if self.keySet and self.linkKeys.isChecked():
            name = "删除跨属性关键帧"
        if self.activeTransition:
            name = "移除转场"
        delete.setText(name)
        delete.setToolTip(workspace.tip(delete))
        ripple = self.editBtns[3]
        ripple.setText(f"波纹删除 {len(selected)} 段" if many else "波纹删除")
        ripple.setToolTip(
            workspace.tip(ripple, ripple.text() + " · 各轨独立前移，字幕和标记不动")
        )
        for obj in ripple.associatedObjects():
            if hasattr(obj, "defaultAction"):
                obj.setAccessibleName(ripple.text())
        for obj in delete.associatedObjects():
            if hasattr(obj, "defaultAction"):
                obj.setAccessibleName(name)
        self.props.setEnabled(editable)
        self.parameters.setEnabled(not many)
        can_speed = editable and not many and c["kind"] in ("audio", "video")
        self.speed.setEnabled(can_speed and not retime.special(c))
        self.resetSpeed.setEnabled(
            can_speed and (c.get("speed", 100) != 100 or "ramp" in c)
        )
        self.channelMenu.setEnabled(bool(c) and not many)
        if not c:
            for cmd in (
                self.prevKey,
                self.nextKey,
                self.clearKeys,
                self.interval,
                self.moveKey,
            ):
                cmd.setEnabled(False)
        self.resetBtn.setEnabled(
            editable and not many and c["kind"] not in ("audio", "sound")
        )
        self.resetColor.setEnabled(
            editable
            and not many
            and c["kind"] not in ("audio", "sound")
            and color_active(c)
        )
        self.fields["track"].setToolTip(f"轨道    T1 … T{count}    Esc 还原")
        with QSignalBlocker(self.fields["track"]):
            self.fields["track"].setMaximum(count)
        self.inspector.setCurrentIndex(int(bool(c)))
        for a in self.transport:
            a.setEnabled(bool(c))
        self.exportBtn.setEnabled(bool(c) and "export" not in self.jobs)
        self.undoBtn.setEnabled(bool(self.undo))
        self.redoBtn.setEnabled(bool(self.redo))
        if self.statusBar().currentMessage() in (
            self.empty_hint(),
            workspace.EDIT_HINT,
        ):
            self.note(workspace.EDIT_HINT if self.d else self.empty_hint())
        if not self.d:
            self.view.align_import()
        self.view.button.setVisible(not self.d)
        self.line.updateRange()
        self.line.update()
        self.total.setText(
            f"{count} 轨    总长   " + tc(duration(self.d), self.d) + "    "
        )
        title = (self.path.name if self.path else "未命名工程") + (
            "  •" if self.changed() else ""
        )
        self.name.setText(
            self.name.fontMetrics().elidedText(title, Qt.ElideMiddle, 238)
        )
        if self.nested:
            self.name.setText("子序列" + ("  •" if self.changed() else ""))
        self.name.setToolTip(str(self.path) if self.path else title)
        self.setWindowTitle(title + "   —   Lilier Cut  " + VERSION)
        if self.assistant is not None and self.assistant.isVisible():
            self.assistant.sync()
        self.effectPanel.sync(c, editable and not many)
        self.transitionPanel.sync()
        if c:
            if self.propsIndex != self.i:
                self.propScroll.verticalScrollBar().setValue(0)
                self.propsIndex = self.i
            scope = (
                f"组 {c['group']} · {len(selected)} 段"
                if whole
                else f"已选 {len(selected)} 段"
                if many
                else ""
            )
            prefix = ("已锁定   " if not editable else "") + (
                scope + "   " if scope else ""
            )
            metrics = self.cliptitle.fontMetrics()
            self.cliptitle.setToolTip(prefix + c["path"])
            self.line.setAccessibleDescription(prefix + Path(c["path"]).name)
            if self.activeTransition:
                spec = c[transitions.OUT]
                self.line.setAccessibleDescription(
                    f"转场 {transitions.title(spec)}，{spec['frames']} 帧，"
                    + self.transitionPanel.status.text()
                )
            self.cliptitle.setText(
                prefix
                + metrics.elidedText(
                    Path(c["path"]).name,
                    Qt.ElideMiddle,
                    max(0, 246 - metrics.horizontalAdvance(prefix)),
                )
            )
            with QSignalBlocker(self.speed):
                self.speed.setValue(c.get("speed", 100))
            for k, s in self.fields.items():
                with QSignalBlocker(s):
                    s.setValue(c.get(k, COLOR_DEFAULTS.get(k)) + int(k == "track"))
                s.setEnabled(
                    (not many or k in ("start", "track"))
                    and not ("ramp" in c and k in ("src", "length"))
                )
        else:
            self.view.img = None
            self.view.update()
            self.filters.frame_changed()
            self.visuals.frame_changed()
            self.line.setAccessibleDescription("空时间轴")
            self.cliptitle.setText("片段参数")
            self.copyKey.setEnabled(False)
            self.pasteKey.setEnabled(False)
        self.gradePanel.sync(c, editable and not many)
        for clip in layers.media(self.d):
            p = clip["path"]
            if p not in self.assets:
                self.assets.append(p)
                workspace.add_asset(
                    self, dict(clip, kind="video") if clip.get("part") else clip
                )
                if clip["audio"] or clip.get("part"):
                    self.wavequeue.append(p)
        self.filterAssets(self.search.text())
        self.assetCount.setText(
            f"{len(self.assets)} 项素材    ·    双击添加到时间轴"
            if self.assets
            else workspace.tip(self.importAction, "导入素材")
        )
        self.positionUI()
        self.waveform()
        self.proxies.next()

    def waveform(self):
        if not self.wavequeue or "wave" in self.jobs:
            return
        path = self.wavequeue.pop(0)

        def ready(data):
            self.waves[path] = data
            self.line.update()
            self.waveform()

        self.job(
            "wave",
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                path,
                "-map",
                "0:a:0",
                "-af",
                "aformat=channel_layouts=mono,aeval=abs(val(0)),aresample=300",
                "-f",
                "u8",
                "-",
            ],
            ready,
            lambda e: self.waveform(),
        )

    def selection(self):
        return expand_selection(self.d, self.multi | {self.i}) if self.d else set()

    def selectAllClips(self):
        self.activeTransition = None
        self.keySet.clear()
        self.multi = set(range(len(self.d)))
        self.refresh()

    def canRemove(self, t):
        return (
            track_count(self.d) > 1
            and t not in self.line.locked
            and not any(c["track"] == t for c in self.d)
        )

    def detach(self):
        if not self.d:
            return
        c = self.d[self.i]
        for t in range(min(MAX_TRACKS, track_count(self.d) + 1)):
            if t in self.line.locked or any(
                x["track"] == t
                and x["start"] < c["start"] + c["length"]
                and c["start"] < x["start"] + x["length"]
                for x in self.d
            ):
                continue
            return self.apply("detach", track=t)
        self.note("没有可放置声音的空闲轨道")

    def join(self):
        if not self.joinBtn.isEnabled():
            return
        self.i, other = sorted(
            self.selection(), key=lambda i: self.d[i]["kind"] in ("audio", "sound")
        )
        self.apply("join", other=other)

    def copy_attributes(self):
        # core.edit replaces the document. Keep an independent snapshot across undo and relink.
        from copy import deepcopy

        self.attr_source = deepcopy(self.d[self.i])
        self.refresh()
        self.note("已复制属性 · 选择目标片段后" + self.hint("paste_attrs", "粘贴属性"))

    def paste_attributes(self):
        if not self.pasteAttrs.isEnabled():
            return
        if self.line.drag or self.view.origin:
            self.note("请先结束拖动或按 Esc 取消")
            return
        if self.playing:
            self.seek(self.f)
        doc, source, selected = self.d, self.attr_source, self.selection()
        targets = [doc[j] for j in sorted(selected)]
        options = workspace.choose_attributes(self, source, targets)
        if not options:
            return
        if self.d is not doc or self.selection() != selected:
            self.note("目标已变化，请重新选择片段并粘贴")
            return
        if self.apply("attributes", source=source, **options):
            self.note(f"已粘贴到 {len(targets)} 个片段 · " + self.hint("undo", "撤销"))

    def key_scope(self):
        return None if self.linkKeys.isChecked() else self.keyChannel

    def key_scope_name(self):
        return (
            clip_channels(self.d[self.i]).get(self.key_scope(), "跨属性")
            if self.d
            else "关键帧"
        )

    def key_description(self):
        if self.linkKeys.isChecked():
            groups = grouped_frames(self.d[self.i], self.keySet)
            return f"{len(groups)} 属性 · {sum(map(len, groups.values()))} 点"
        return f"{len(self.keySet)} 个关键帧"

    def change_key_scope(self):
        self.select_keys()
        self.line.setFocus()
        if self.linkKeys.isChecked():
            self.note("跨属性已开启 · Shift 框选或单击菱形选择同一时刻的所有关键帧")
        else:
            self.note("仅编辑当前属性的关键帧")

    def select_keys(self, frames=()):
        if self.playing:
            self.seek(self.f)
        self.keySet = set(frames)
        self.keyOwner = self.d[self.i] if self.keySet else None
        self.refresh()
        if self.keySet:
            scope = self.key_scope_name()
            if self.linkKeys.isChecked():
                scope = "、".join(
                    clip_channels(self.keyOwner)[k]
                    for k in grouped_frames(self.keyOwner, self.keySet)
                )
            self.note(f"已选 {scope} · 拖动平移 · Esc 取消选择")

    def select_all_keys(self):
        self.select_keys(keyframes(self.d[self.i], self.key_scope()))

    def edit_selection(self, action, **kw):
        kw.update(action=action, frames=sorted(self.keySet))
        if self.linkKeys.isChecked():
            return self.apply("key_bundle", **kw)
        return self.apply("key_group", channel=self.key_scope(), **kw)

    def shift_keys(self, delta, anchor=None):
        frames = sorted(self.keySet)
        if not frames or not delta:
            return
        if self.edit_selection("move", delta=delta):
            self.select_keys(f + delta for f in frames)
            self.seek((frames[0] if anchor is None else anchor) + delta)
            self.line.follow()

    def delete_selection(self):
        if self.activeTransition:
            self.apply("transition", kind="remove")
        elif self.keySet:
            self.edit_selection("delete")
        else:
            self.apply(
                "ripple" if self.cutMode.currentData() == "magnetic" else "delete"
            )

    def copy_key(self):
        channel = self.key_scope()
        frames = self.keySet or {self.f}
        if not channel:
            bundle = copy_bundle(self.d[self.i], frames)
            self.clipboard_key = None, bundle
            count = sum(map(len, bundle.values()))
            self.note(f"已复制 {len(bundle)} 项属性的 {count} 个关键帧")
        else:
            self.clipboard_key = channel, copy_points(self.d[self.i], channel, frames)
            self.note(f"已复制 {len(frames)} 个{self.key_scope_name()}关键帧")
        self.positionUI()

    def paste_key(self):
        channel, points = self.clipboard_key
        if channel is None:
            if self.apply("key_bundle", action="paste", frame=self.f, points=points):
                self.linkKeys.setChecked(True)
                self.select_keys(self.f + p[0] for pts in points.values() for p in pts)
            return
        if len(points) == 1:
            value = points[0][1]
            kw = (
                dict(x=value[0], y=value[1])
                if channel == "motion"
                else dict(value=value[0])
            )
            if self.apply("key", frame=self.f, channel=channel, **kw):
                self.linkKeys.setChecked(False)
                self.choose_channel(channel)
                self.positionUI()
        elif self.apply(
            "key_group", action="paste", frame=self.f, channel=channel, points=points
        ):
            self.linkKeys.setChecked(False)
            self.choose_channel(channel)
            self.select_keys(self.f + p[0] for p in points)

    def jumpKey(self, direction):
        if not self.d:
            return
        targets = [
            f
            for f in keyframes(self.d[self.i], self.key_scope())
            if direction * (f - self.f) > 0
        ]
        if targets:
            self.seek(min(targets, key=lambda f: abs(self.f - f)))
            self.line.follow()

    def toggleKey(self):
        if self.d:
            channel = self.keyChannel
            self.apply(
                "unkey" if self.f in keyframes(self.d[self.i], channel) else "key",
                channel=channel,
                frame=self.f,
            )

    def moveClip(self, merge=None, **kw):
        if not self.d:
            return
        k = next(iter(kw))
        channel = "motion" if k in ("x", "y") else k
        if channel in CHANNELS and anchors(self.d[self.i], channel):
            self.apply(
                "key",
                frame=self.f,
                channel=channel,
                merge=merge,
                **(kw if channel == "motion" else {"value": kw[k]}),
            )
        else:
            self.apply("set", merge=merge, **kw)

    def positionUI(self):
        if not self.d:
            return
        c = self.d[self.i]
        inside = c["start"] <= self.f < c["start"] + c["length"]
        channel = self.keyChannel
        times = keyframes(c, channel)
        marked = self.f in times
        linked = self.linkKeys.isChecked()
        all_times = keyframes(c) if linked else times
        selectable = self.f in all_times
        if self.selectKeysBtn.property("linked") != linked:
            self.selectKeysBtn.setProperty("linked", linked)
            label = "全选片段关键帧" if linked else "全选当前属性关键帧"
            self.selectKeysBtn.setText(label)
            self.selectKeysBtn.setToolTip(workspace.tip(self.selectKeysBtn))
        single = len(self.selection()) == 1
        writable = single and c["track"] not in self.line.locked
        self.clearKeys.setEnabled(writable and inside and bool(anchors(c, channel)))
        for key, button in self.keyButtons.items():
            enabled = writable and inside and key in self.availableChannels
            button.setEnabled(enabled)
            exists = marked if key == channel else self.f in keyframes(c, key)
            if button.property("marked") != exists:
                button.setProperty("marked", exists)
                button.setIcon(
                    workspace.icon("marked" if exists else "key", workspace.FOCUS)
                )
                title = ("移除" if exists else "添加") + CHANNELS[key] + "关键帧"
                button.setAccessibleName(title)
                button.setToolTip(title + " · 右键编辑动画")
        self.markKeyBtn.setEnabled(writable and selectable)
        self.moveKey.setEnabled(writable and (selectable or bool(self.keySet)))
        if (
            self.moveKey.property("group") != bool(self.keySet)
            or self.moveKey.property("linked") != linked
        ):
            self.moveKey.setProperty("linked", linked)
            self.moveKey.setProperty("group", bool(self.keySet))
            self.moveKey.setText("整组平移…" if self.keySet else "移动到帧…")
            self.moveKey.setToolTip(
                "按帧数平移所选关键帧"
                if self.keySet
                else (
                    "移动播放头处所有属性的关键帧"
                    if linked
                    else "移动当前属性在播放头处的关键帧"
                )
            )
        self.interval.setEnabled(writable and marked and self.f != times[-1])
        self.selectKeysBtn.setEnabled(writable and bool(all_times))
        self.copyKey.setEnabled(single and (selectable or bool(self.keySet)))
        if self.copyKey.property("group") != bool(self.keySet):
            self.copyKey.setProperty("group", bool(self.keySet))
            name = "复制所选关键帧" if self.keySet else "复制当前关键帧"
            self.copyKey.setText(name)
            self.copyKey.setToolTip(workspace.tip(self.copyKey))
        can_paste = False
        if self.clipboard_key:
            k, points = self.clipboard_key
            channels = [k] if k else points.keys()
            can_paste = all(ch in self.availableChannels for ch in channels)
        self.pasteKey.setEnabled(writable and inside and can_paste)
        self.prevKey.setEnabled(bool(all_times and self.f > all_times[0]))
        self.nextKey.setEnabled(bool(all_times and self.f < all_times[-1]))
        values = dict(zip(("x", "y"), position(c, self.f)))
        for k in ("scale", "angle", "opacity", "gain", *COLOR_DEFAULTS):
            values[k] = value_at(c, self.f, k)
        for k, v in values.items():
            field = self.fields[k]
            prop = "motion" if k in ("x", "y") else k
            field.setEnabled(
                single
                and prop in self.availableChannels
                and (inside or not anchors(c, prop))
            )
            if field.value() != v:
                with QSignalBlocker(field):
                    field.setValue(v)
            if hasattr(field, "slider"):
                field.slider.sync()
        self.gradePanel.sync_frame()
        self.effectPanel.sync_frame(c, inside)

    def state(self, track_change=None):
        return (
            self.d,
            self.i,
            self.f,
            self.multi.copy(),
            self.keySet.copy(),
            self.keyChannel,
            self.linkKeys.isChecked(),
            self.activeTransition,
            track_change,
        )

    def apply_proposal(self, source, indices, proposal):
        from ai_edit import targets

        if (
            self.d is not source
            or self.line.drag
            or self.view.origin
            or self.playing
            or indices != targets(self.d, self.selection(), self.line.locked)
        ):
            raise ValueError("工程或选择已变化，请重新生成方案")
        check(proposal.document)
        self.undo.append(self.state())
        self.undo = self.undo[-100:]
        self.redo.clear()
        self.d = proposal.document
        self.multi = set(proposal.selection) if len(proposal.selection) > 1 else set()
        self.keySet.clear()
        self.commit(self.f)
        self.note("已应用剪辑方案 · " + self.hint("undo", "整组撤销"))

    def apply(self, op, merge=None, **kw):
        if op in (
            "aex",
            "layer",
            "nest",
            "expand",
            "replace_children",
            "layer_style",
            "look",
            "track_audio",
            "png_sequence",
            "anchor",
        ) and (self.view.origin or self.line.drag):
            self.note("请先结束拖动或按 Esc 取消")
            return False
        if self.nested and op=="finish" and kw.get("aspect"):
            self.note("请在主时间轴改变工程画幅")
            return False
        if self.nested and op in ("captions", "aspect", "point", "mark", "track_audio"):
            self.note("请在主时间轴设置字幕、画幅、标记和轨道混音")
            return False
        if op in ("ripple", "ripple_trim", "roll", "magnetic_move") and (
            self.line.drag or self.view.origin or self.keySet
        ):
            self.note("请先按 Esc 结束拖动或取消关键帧选择")
            return False
        if op in (
            "reverse",
            "freeze",
            "ramp",
            "captions",
            "aspect",
            "framing",
            "finish",
            "mark",
            "point",
            "fade",
            "audio_fx",
            "stems",
            "crossfade",
            "close_gaps",
        ) and (self.line.drag or self.view.origin):
            self.note("请先结束拖动或按 Esc 取消")
            return False
        if op in ("aspect", "captions", "close_gaps", "mark", "point", "track_audio"):
            if op == "close_gaps" and kw.get("track") in self.line.locked:
                self.note("轨道已锁定")
                return False
            try:
                updated = edit(self.d, op, **kw)
            except (ValueError, OSError) as exc:
                self.note(str(exc))
                return False
            if updated == self.d:
                return False
            self.undo.append(self.state())
            self.undo = self.undo[-100:]
            self.redo.clear()
            destination = self.f
            if op == "close_gaps":
                for old, new in zip(self.d, updated):
                    if (
                        old["track"] == kw["track"]
                        and old["start"] <= self.f < old["start"] + old["length"]
                    ):
                        destination += new["start"] - old["start"]
                        break
            self.d = updated
            if op == "point":
                # Marking a beat while playing must not seek, reset decoding or restart audio.
                if self.keyOwner is not None and self.d:
                    self.keyOwner = self.d[self.i]
                self.refresh()
                if not self.autosave.isActive():
                    self.autosave.start(1500)
                return True
            self.commit(destination)
            return True
        if op == "transition" and (self.line.drag or self.view.origin):
            self.note("请先结束拖动或按 Esc 取消")
            return False
        if op.startswith("effect_") and self.line.drag:
            self.note("请先结束拖动或按 Esc 取消")
            return False
        if op in ("group", "ungroup", "split", "trim") and self.line.drag:
            self.note("请先结束拖动或按 Esc 取消")
            return False
        tracks = op in ("add_track", "remove_track")
        if op not in ("add", "layer", "png_sequence") and not tracks and not self.d:
            return False
        selected = self.selection()
        if op == "remove_track":
            kw.setdefault("track", track_count(self.d) - 1)
        if op == "remove_track" and not self.canRemove(kw["track"]):
            self.note("只能删除未锁定的空轨")
            return False
        if op == "relink" and any(
            c["track"] in self.line.locked
            and any(m["path"] == self.d[self.i]["path"] for m in layers.media([c]))
            for c in self.d
        ):
            self.note("同源片段所在轨道已锁定")
            return False
        if not tracks and (
            kw.get("track") in self.line.locked
            or (
                op not in ("add", "layer", "png_sequence")
                and any(self.d[i]["track"] in self.line.locked for i in selected)
            )
        ):
            self.note("轨道已锁定")
            self.refresh()
            return False
        if op == "expand" and any(
            self.d[self.i]["track"] + x["track"] in self.line.locked
            for x in self.d[self.i].get("children", [])
        ):
            self.note("展开目标轨道已锁定")
            return False
        if op == "stems" and set(kw["tracks"]) & self.line.locked:
            self.note("分离目标轨道已锁定")
            return False
        if op in ("transition", "crossfade", "nest", "audio_fx"):
            kw["indices"] = sorted(selected)
        elif op == "ripple":
            first = min((self.d[j] for j in selected), key=lambda c: c["start"])
            kw.update(indices=sorted(selected), action=op)
            op = "batch"
        elif op in ("attributes", "group", "ungroup"):
            kw.update(indices=sorted(selected), action=op)
            op = "batch"
        elif (
            len(selected) > 1
            and not tracks
            and op not in ("add", "join", "relink", "layer", "png_sequence")
        ):
            if op == "set" and kw.keys() <= {"start", "track"}:
                c = self.d[self.i]
                kw = dict(
                    frames=kw.get("start", c["start"]) - c["start"],
                    tracks=kw.get("track", c["track"]) - c["track"],
                )
                op = "move"
            if op not in ("move", "delete", "duplicate", "split", "trim"):
                self.note("请先单选片段")
                return False
            if any(
                self.d[i]["track"] + kw.get("tracks", 0) in self.line.locked
                for i in selected
            ):
                self.refresh()
                self.note("目标轨道已锁定")
                return False
            kw.update(indices=sorted(selected), action=op)
            op = "batch"
        try:
            d = edit(self.d, op, self.i, **kw)
        except Exception as e:
            self.refresh()
            self.note(str(e))
            return False
        if self.d == d:
            return False
        if merge is None or self.d[self.i] is merge:
            change = (
                kw.get("track", track_count(self.d))
                if tracks or track_count(d) != track_count(self.d)
                else None
            )
            self.undo.append(self.state(change))
            self.undo = self.undo[-100:]
        self.redo.clear()
        old_size = len(self.d)
        self.d = d
        if tracks:
            self.remapLocks(
                kw.get("track", track_count(d) - 1), 1 if op == "add_track" else -1
            )
        elif op == "batch" and kw["action"] == "split":
            self.i = len(d) - len(selected) + kw["indices"].index(self.i)
            self.multi.clear()
        elif op == "batch" and kw["action"] == "duplicate":
            self.multi = set(range(len(d) - len(selected), len(d)))
            self.i = min(self.multi)
        elif op == "batch" and kw["action"] in ("group", "ungroup"):
            self.multi = selected
        elif op in ("transition", "crossfade", "audio_fx"):
            self.multi = selected
        elif op != "batch" or kw["action"] not in ("move", "attributes", "trim"):
            self.multi.clear()
        if op == "join" and kw["other"] < self.i:
            self.i -= 1
        if op in ("add", "duplicate", "nest", "layer", "png_sequence") or (
            op == "aex" and "track" in kw
        ):
            self.i = len(d) - 1
        if op == "expand":
            self.multi = set(range(self.i, self.i + len(d) - old_size + 1))
        if op == "split":
            self.i += 1
        if op == "freeze" and self.d[self.i]["start"] != kw["frame"]:
            self.i += 1
        destination = (
            d[self.i]["start"]
            if op in ("add", "duplicate", "layer", "png_sequence")
            else self.f
        )
        if op == "batch" and kw["action"] == "ripple":
            destination = first["start"]
            if d:
                self.i = min(
                    range(len(d)),
                    key=lambda j: (
                        d[j]["track"] != first["track"],
                        d[j]["start"] < destination,
                        abs(d[j]["start"] - destination),
                    ),
                )
        elif op in ("ripple_trim", "roll", "magnetic_move"):
            c = d[self.i]
            destination = c["start"]
            if kw.get("side") == "right":
                destination += c["length"] - int(op == "ripple_trim")
        if op == "batch" and kw["action"] == "trim":
            c = d[self.i]
            destination = (
                c["start"] if kw.get("left_delta") else c["start"] + c["length"] - 1
            )
        self.commit(destination)
        if op == "batch" and kw["action"] == "ripple":
            self.note(
                f"已波纹删除 {len(selected)} 段 · 字幕和标记未移动 · "
                + self.hint("undo", "撤销")
            )
        if op == "batch" and kw["action"] in ("group", "ungroup"):
            self.note(
                f"已编组 {len(selected)} 段 · " + self.hint("ungroup", "取消编组")
                if kw["action"] == "group"
                else "已取消编组 · " + self.hint("undo", "撤销")
            )
        if op == "add_track":
            self.line.reveal(track_count(d) - 1)
        elif op == "detach":
            self.line.reveal(d[-1]["track"])
            self.note(f"声音已分离到 T{d[-1]['track'] + 1}")
        elif self.d:
            self.line.reveal(self.d[self.i]["track"])
        return True

    def remapLocks(self, at, delta):
        self.line.locked = {
            t if t < at else t + delta for t in self.line.locked if delta > 0 or t != at
        }

    def commit(self, f):
        self.refresh()
        self.seek(f)
        self.line.follow()
        if not self.autosave.isActive():
            self.autosave.start(1500)

    def history(self, a, b):
        if self.line.drag:
            self.line.cancel_drag()
            return
        if a:
            state = a.pop()
            at = state[-1]
            b.append(self.state(at))
            count = track_count(self.d)
            (
                self.d,
                self.i,
                f,
                self.multi,
                self.keySet,
                channel,
                linked,
                self.activeTransition,
                _,
            ) = state
            self.sync_channels(self.d[self.i] if self.d else None, channel)
            self.linkKeys.setChecked(linked)
            self.keyOwner = self.d[self.i] if self.keySet else None
            if at is not None:
                self.remapLocks(at, track_count(self.d) - count)
            had_effects = self.effectPanel.has_content
            self.commit(f)
            if not had_effects and self.effectPanel.has_content:
                self.effectPanel.reveal()
            self.note("已撤销" if a is self.undo else "已重做")
            if self.d:
                self.line.reveal(self.d[self.i]["track"])

    def add(self, path, track=None):
        if track is None:
            track = (
                1
                if Path(path).suffix.lower()
                in (".wav", ".flac", ".aac", ".ogg", ".m4a", ".mp3")
                else 0
            )
        if track_count(self.d) == 1 and track == 1:
            track = 0
        return self.apply(
            "add",
            path=path,
            track=track,
            start=max(
                (c["start"] + c["length"] for c in self.d if c["track"] == track),
                default=0,
            ),
        )

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasFormat(
            "application/x-lilier-effect"
        ):
            e.acceptProposedAction()

    def dropEvent(self, e):
        pt = self.line.mapFrom(self, e.position().toPoint())
        from resource_ui import MIME

        if e.mimeData().hasFormat(MIME):
            index, _ = self.line.hit(pt)
            for browser in (self.filters, self.visuals):
                if e.source() is browser.tiles and index is not None:
                    self.i = index
                    self.multi.clear()
                    self.refresh()
                    browser.put(bytes(e.mimeData().data(MIME)).decode())
                    e.acceptProposedAction()
                    return
            self.note("请拖到可编辑的画面片段上")
            return
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self.add(
                    u.toLocalFile(),
                    self.line.track(pt.y())
                    if self.line.rect().contains(pt) and pt.y() >= self.line.track_top
                    else None,
                )
        e.acceptProposedAction()

    def load(self):
        for p in QFileDialog.getOpenFileNames(self, "导入视频、音频或图片")[0]:
            self.add(p)

    def relink(self):
        if not self.d:
            return
        p = QFileDialog.getOpenFileName(self, "重新链接同源的全部片段")[0]
        if p:
            self.apply("relink", path=p)

    def snapshot(self):
        try:
            if self.changed():
                save(self.backup, self.d)
            else:
                self.backup.unlink(missing_ok=True)
        except Exception as e:
            self.note("自动保存失败 " + str(e))

    def confirm(self):
        if not self.changed():
            return True
        result = QMessageBox.question(
            self,
            "未保存的更改",
            "是否保存当前工程？",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        return result == QMessageBox.Discard or (
            result == QMessageBox.Save and self.write()
        )

    def replace(self, d, path, saved):
        self.titlePanel.clear()
        if hasattr(self, "bridge"):
            self.bridge.stop()
        self.autosave.stop()
        self.undo.clear()
        self.redo.clear()
        self.cancel("view")
        self.ram.clear()
        self.cache_stats()
        self.cancel("wave")
        self.wavequeue.clear()
        self.assets.clear()
        self.cancel("thumb")
        self.thumbqueue.clear()
        self.thumbs.clear()
        self.search.clear()
        self.bin.clear()
        self.line.locked.clear()
        self.line.captionLane = 0
        self.activeTransition = None
        with QSignalBlocker(self.cutMode):
            self.cutMode.setCurrentIndex(0)
        self.cutModes[0].setChecked(True)
        self.linkKeys.setChecked(False)
        self.keySet.clear()
        self.vertical.setValue(0)
        self.multi.clear()
        self.propsIndex = None
        self.i = 0
        self.path = path
        self.saved = saved
        self.d = d
        self.version = path.stat().st_mtime_ns if path else None
        self.savedFormat = format_version(d)
        self.commit(0)

    def new(self):
        if self.confirm():
            self.replace([], None, [])

    def read(self, path, restore=False):
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            import copy

            raw = unpack(raw)
            d = copy.deepcopy(raw)
            for old in dict.fromkeys(c["path"] for c in layers.media(d)):
                if Path(old).is_file():
                    continue
                new = QFileDialog.getOpenFileName(
                    self, "找不到 " + Path(old).name + "，请选择替代文件"
                )[0]
                if not new:
                    return
                m = probe(new, canvas.rate(d))
                relink_all(d, old, m)
            check(d)
            if not self.confirm():
                return
            self.replace(
                d,
                None if restore else path,
                None if restore or d != check_defaults(raw) else d,
            )
        except Exception as e:
            QMessageBox.warning(self, "无法打开", str(e))

    def open(self):
        path = QFileDialog.getOpenFileName(self, "打开工程", "", "Lilier (*.lilier)")[0]
        if path:
            self.read(Path(path))

    def recover(self):
        files = sorted(
            self.root.glob("recovery*.lilier"),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
        if not files:
            self.note("没有自动保存的工程")
            return
        if len(files) > 1:
            p = QFileDialog.getOpenFileName(
                self, "恢复自动保存", str(self.root), "恢复文件 (recovery*.lilier)"
            )[0]
            if p:
                self.read(Path(p), True)
        else:
            self.read(files[0], True)

    def startup(self):
        if self.backup.exists():
            result = QMessageBox.question(
                self,
                "恢复工程",
                "发现上次未保存的编辑。现在恢复吗？",
                QMessageBox.Yes | QMessageBox.No,
            )
            if result == QMessageBox.Yes:
                self.read(self.backup, True)
            if self.saved is not None and self.backup.exists():
                self.backup.rename(self.root / f"recovery-{uuid.uuid4().hex}.lilier")

    def write(self, other=False):
        p = self.path
        version = format_version(self.d)
        upgrade = p and version > self.savedFormat
        if p and (not p.exists() or p.stat().st_mtime_ns != self.version):
            QMessageBox.warning(
                self, "工程已变更", "磁盘上的版本已变化。请保存为新文件。"
            )
            other = True
        if other or not p or upgrade:
            title = "保存新版副本（旧版无法打开）" if upgrade else "保存工程"
            from launch_ui import VERSION

            initial = str(p.with_name(p.stem + f"-{VERSION}.lilier")) if upgrade else ""
            name = QFileDialog.getSaveFileName(
                self, title, initial, "Lilier (*.lilier)"
            )[0]
            if not name:
                return False
            p = Path(name if name.endswith(".lilier") else name + ".lilier")
            if upgrade and p.resolve() == self.path.resolve():
                self.note("请另存为新文件，以保留旧版工程")
                return False
        try:
            save(p, self.d)
            self.version = p.stat().st_mtime_ns
            self.path = p
            self.saved = self.d
            self.savedFormat = version
            self.snapshot()
            self.refresh()
            self.note("已保存 " + str(p))
            return True
        except Exception as e:
            QMessageBox.warning(self, "保存失败", str(e))
            return False

    def stamp(self, previous=None):
        self.clock.setText(tc(self.f, self.d))
        self.positionUI()
        if previous is None:
            self.line.update()
        else:
            self.line.advance_head(previous, self.f)

    def cancel(self, key):
        p = self.jobs.pop(key, None)
        if p:
            p.kill()
            p.waitForFinished(500)

    def job(self, key, a, done, failed=None, progress=None):
        self.cancel(key)
        try:
            a = graph_args(a, Path(self.tmp.name) / (key + ".ffgraph"))
        except (OSError, ValueError) as exc:
            (failed or self.note)(str(exc))
            return
        p = QProcess(self)
        self.jobs[key] = p

        def end(code, *_):
            # A queued completion can outlive the editor or a nested callback.
            if not isValid(p):
                if self.jobs.get(key) is p:
                    del self.jobs[key]
                return
            if self.jobs.get(key) == p:
                del self.jobs[key]
                if code:
                    (failed or self.note)(
                        bytes(p.readAllStandardError()).decode(errors="replace")[-300:]
                        or p.errorString()
                    )
                else:
                    done(bytes(p.readAllStandardOutput()))
            if isValid(p):
                p.deleteLater()

        p.finished.connect(end)
        p.errorOccurred.connect(
            lambda err: end(1) if err == QProcess.FailedToStart else None
        )
        if progress:
            p.readyReadStandardOutput.connect(
                lambda: progress(bytes(p.readAllStandardOutput()))
            )
        p.start(a[0], a[1:])

    def direct(self):
        if (
            len(self.d) != 1
            or canvas.aspect(self.d) != canvas.DEFAULT
            or canvas.lanes(self.d)
            or getattr(self.d, "fill", False)
        ):
            return False
        c = self.d[0]
        return (
            c["kind"] == "video"
            and (
                c.get("cadence") == canvas.rate(self.d)
                or (
                    canvas.rate(self.d) == 30
                    and "cadence" not in c
                    and c.get("cut_30", True)
                )
            )
            and layers.audible(self.d, c["track"])
            and not retime.special(c)
            and "masks" not in c
            and "parent" not in c
            and "matte" not in c
            and "frei0r" not in c
            and "aex" not in c
            and "look" not in c
            and "finish" not in c
            and "framing" not in c
            and "audio_fx" not in c
            and "fades" not in c
            and not color_active(c)
            and not c.get("motion")
            and not c.get("keys")
            and not c.get("part")
            and c.get("speed", 100) == 100
            and not c.get("phase")
            and not effects.active(c)
            and not any(c[k] for k in ("x", "y", "angle", "start", "src"))
            and c["length"] == c["total"]
            and c["opacity"] == c["scale"] == c["gain"] == 100
        )

    def seek(self, f):
        self.transitionPanel.stop_preview()
        active = self.playing or self.preview.reader is not None
        self.playing = False
        if active:
            workspace.playback(self, False)
            self.player.pause()
            self.preview.stop()
        self.seek_id += 1
        self.currentKey = None
        self.view.hover_fx = None
        previous = self.f
        self.f = max(0, min(f, duration(self.d) - 1))
        self.seek_delta = self.f - previous
        self.stamp(previous)
        try:
            self.preview.reset(self.proxies.document(), self.res.currentData())
        except OSError as exc:
            self.note(str(exc))
            return
        if self.d:
            self.currentKey = self.preview.frame_key(self.f)
            if self.currentKey in self.ram:
                self.timer.stop()
                self.showImage(self.ram[self.currentKey])
            elif not self.timer.isActive() and self.reading is None:
                # Coalesce, never postpone an outstanding request on every mouse move.
                self.timer.start(0)
            self.preview.prefetch.start(250)
        else:
            self.timer.stop()
            self.preview.prefetch.stop()

    def showImage(self, img):
        if not img.isNull():
            self.view.img = img
            self.view.update()
            if not self.playing:
                self.filters.frame_changed()
                self.visuals.frame_changed()

    def receive_window(self, request, key, frames):
        pending = self.reading
        if not pending or request != pending[0]:
            return
        self.reading = None
        self.decoder_idle.start(1600)
        if self.playing or self.currentKey is None:
            return
        segment, target = key
        if pending[1] is self.preview.ranges:
            if target in frames:
                for offset, image in frames.items():
                    if offset != target:
                        self.ram.put((segment, offset), image)
                self.from_cache(key, frames[target], pending[1])
            elif key == self.currentKey:
                self.still(False)
                return
        if key != self.currentKey:
            if self.currentKey in self.ram:
                self.showImage(self.ram[self.currentKey])
            else:
                self.timer.start(0)

    def from_cache(self, key, img, ranges=None):
        if not img.isNull():
            self.ram.put(key, img)
            if not self.playing and key == self.currentKey:
                self.showImage(img)
            elif (
                not self.playing
                and self.line.drag
                and self.line.drag[0] == "seek"
                and self.currentKey is not None
                and self.currentKey not in self.ram
                and ranges is self.preview.ranges
            ):
                # In-flight frames may trail the pointer during a drag. Never
                # assign them to the new key, or display one after release.
                self.showImage(img)
            self.cache_changed()

    def still(self, cached=True):
        if (
            not self.d
            or self.playing
            or self.currentKey is None
            or self.reading is not None
        ):
            return
        key = self.currentKey
        if key in self.ram:
            self.showImage(self.ram[key])
            return
        k, start, n = self.preview.segment(self.f)
        doc = self.preview.d
        fps = canvas.rate(doc)
        disk = k in self.preview.ready
        if cached and (disk or self.simple_source(doc)):
            offset = self.f - start
            if disk:
                self.preview.ready.move_to_end(k)
                path = self.preview.path(k)
                identity = ("segment", k)
                shift = 0
                output = None
            else:
                c = doc[0]
                path = c["path"]
                identity = (path, self.preview.versions[path])
                shift = start + c["src"] - c["start"]
                output = canvas.dimensions(doc, self.preview.h)
            request = self.seek_id
            self.reading = (request, self.preview.ranges)
            self.decoder_idle.stop()
            # Decode the target first in the forward direction, only a few neighbours.
            reach = 4 if abs(self.seek_delta) == 1 else 2
            first = max(0, offset - reach) if -2 <= self.seek_delta < 0 else offset
            last = min(n - 1, offset + reach) if 0 < self.seek_delta <= 2 else offset

            def run():
                try:
                    raw = self.decoder.read(
                        path, identity, shift + first, shift + last, fps, output
                    )
                    frames = {pos - shift: img for pos, img in raw.items()}
                except Exception:
                    self.decoder.close()
                    frames = {}
                self.extracted.emit(request, key, frames)

            self.pool.start(run)
            return
        if "view" in self.jobs:
            return
        ranges = self.preview.ranges

        def done(data):
            if data:
                self.from_cache(key, QImage.fromData(data), ranges)
            if (
                self.currentKey != key
                and not self.playing
                and self.currentKey is not None
            ):
                self.timer.start(0)

        try:
            args = command(doc, "-", self.preview.h, self.f, 1)
            self.job("view", args, done, lambda err: (self.note(err), done(None)))
        except Exception as exc:
            self.note(str(exc))

    def simple_source(self, doc):
        if (
            len(doc) != 1
            or canvas.lanes(doc)
            or canvas.aspect(doc) != canvas.DEFAULT
            or getattr(doc, "fill", False)
        ):
            return False
        c = doc[0]
        return (
            c["kind"] == "video"
            and c.get("cadence") == canvas.rate(doc)
            and c["start"] == 0
            and not retime.special(c)
            and not color_active(c)
            and not any(
                c.get(k)
                for k in (
                    "masks",
                    "parent",
                    "matte",
                    "frei0r",
                    "aex",
                    "look",
                    "framing",
                    "finish",
                    "motion",
                    "keys",
                    "phase",
                    "x",
                    "y",
                    "angle",
                )
            )
            and not effects.active(c)
            and c.get("speed", 100) == 100
            and c["scale"] == c["opacity"] == 100
        )

    def showFrame(self, index, img, *, composite=True):
        if composite:
            self.currentKey = self.preview.frame_key(index)
            self.ram.put(self.currentKey, img)
            self.cache_changed()
        previous, self.f = self.f, index
        self.showImage(img)
        self.stamp(previous)
        self.line.follow()

    def video(self, v):
        if self.playing and self.direct() and v.isValid():
            self.showFrame(
                max(
                    0,
                    min(
                        duration(self.d) - 1,
                        round(v.startTime() * canvas.rate(self.d) / 1e6),
                    ),
                ),
                v.toImage(),
                composite=False,
            )

    def status(self, s):
        if s == QMediaPlayer.EndOfMedia and self.direct():
            self.finish("播放结束")

    def finish(self, msg):
        self.playing = False
        workspace.playback(self, False)
        self.note(msg)

    def play(self):
        self.transitionPanel.stop_preview()
        self.gradePanel.advanced.stop()
        self.gradePanel.advanced.at=None
        if not self.d:
            return
        if self.playing:
            self.seek(self.f)
            self.note("暂停")
            return
        self.cancel("view")
        self.seek_id += 1
        self.timer.stop()
        self.preview.prefetch.stop()
        try:
            self.preview.reset(self.proxies.document(), self.res.currentData())
        except OSError as e:
            self.note(str(e))
            return
        if self.f == duration(self.d) - 1:
            self.f = 0
        self.playing = True
        workspace.playback(self, True)
        if self.direct():
            self.note("原片直放")
            self.player.setSource(QUrl.fromLocalFile(self.preview.d[0]["path"]))
            self.player.setPosition(round(self.f * 1000 / canvas.rate(self.d)))
            self.player.play()
        else:
            self.note("正在准备播放头附近的画面…")
            self.preview.play(self.f)

    def export(self):
        if not self.d or "export" in self.jobs:
            return
        if self.playing:
            self.seek(self.f)
        options = workspace.export_settings(self)
        if not options:
            return
        ext = {"wav": "wav", "png": "png"}.get(options["encoder"], "mp4")
        p = QFileDialog.getSaveFileName(
            self, "导出到新文件", "", f"{ext.upper()} (*.{ext})"
        )[0]
        if p:
            self.render(
                Path(p if p.lower().endswith("." + ext) else p + "." + ext), **options
            )

    def render(self, path, **options):
        if "export" in self.jobs:
            self.note("请等待当前导出结束")
            return
        if path.exists():
            self.note("目标文件已存在，请使用新名称")
            return
        self.outpart = path.with_name("." + uuid.uuid4().hex + path.suffix.lower())
        try:
            a = export_args(self.d, self.outpart, **options)
        except Exception as exc:
            self.outpart = None
            self.note(str(exc))
            return
        a[1:1] = ["-progress", "pipe:1", "-nostats"]
        self.exportBtn.setEnabled(False)
        self.abort.show()
        self.progress.show()
        self.progress.setRange(0, options.get("count") or duration(self.d))
        self.progress.setValue(0)
        self.note("正在导出 " + path.name)

        def progress(data):
            for line in data.splitlines():
                if line.startswith(b"frame=") and line[6:].strip().isdigit():
                    self.progress.setValue(int(line[6:]))
                elif line.startswith(b"out_time_us=") and line[12:].isdigit():
                    self.progress.setValue(
                        min(
                            self.progress.maximum(),
                            int(line[12:]) * canvas.rate(self.d) // 1000000,
                        )
                    )

        def done(data):
            try:
                if path.exists():
                    raise FileExistsError("导出目标已存在")
                self.outpart.rename(path)
                self.endExport("导出完成 " + str(path))
            except OSError as exc:
                self.endExport(str(exc))

        self.job("export", a, done, self.endExport, progress)

    def endExport(self, msg):
        self.abort.hide()
        self.progress.hide()
        self.exportBtn.setEnabled(bool(self.d))
        self.note(msg)
        if self.outpart:
            self.outpart.unlink(missing_ok=True)
            self.outpart = None

    def cancelExport(self):
        self.cancel("export")
        self.endExport("已取消导出")

    def closeEvent(self, e):
        if (
            "export" in self.jobs
            and QMessageBox.question(self, "正在导出", "取消导出并退出？")
            != QMessageBox.Yes
        ):
            e.ignore()
            return
        if not self.confirm():
            e.ignore()
            return
        if hasattr(self, "bridge"):
            self.bridge.stop()
        self.gradePanel.advanced.dispose()
        self.rail.shutdown()
        self.transitionPanel.stop_preview()
        self.autosave.stop()
        self.backup.unlink(missing_ok=True)
        if self.assistant is not None:
            self.assistant.reject()
        self.preview.stop()
        self.timer.stop()
        if "export" in self.jobs:
            self.cancelExport()
        for k in list(self.jobs):
            self.cancel(k)
        self.decoder_idle.stop()
        self.pool.clear()
        self.pool.waitForDone()
        self.decoder.close()
        self.reading = None
        self.seek_id += 1
        self.ram.clear()
        self.player.stop()
        self.player.setSource(QUrl())
        self.lock.unlock()
        e.accept()


def check_defaults(raw):
    for c in raw:
        c.setdefault("gain", 100)
        c.setdefault("kind", "video")
    return raw


if __name__ == "__main__":
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        if sys.argv[1:] == ["--self-test"]:
            sys.exit("Missing ffmpeg or ffprobe")
        if "splash" in globals():
            splash.close()
        QMessageBox.critical(None, "缺少依赖", "请安装 FFmpeg 和 ffprobe 并加入 PATH。")
        sys.exit(1)
    if sys.argv[1:] == ["--self-test"]:
        for tool in ("ffmpeg", "ffprobe"):
            print(tool, shutil.which(tool), flush=True)
        import smoke

        sys.exit(0)
    splash.stage("正在创建工作区…")
    w = Editor()
    w.show()
    splash.close()
    del splash
    w.startup()
    if len(sys.argv) == 2 and sys.argv[1].lower().endswith(".lilier"):
        w.read(Path(sys.argv[1]))
    sys.exit(app.exec())

"""Opt-in, per-project Agent control over a user-only local Qt pipe."""

import json
import secrets
from PySide6.QtCore import Qt, QObject, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QPlainTextEdit,
    QLineEdit,
)
import core
from ai_ui import button, text
from creative_ui import preview, show_image
from basics_ui import number
from agent_api import Session, OPS
from live_client import endpoint, LIMIT, unique_fields

ALLOWED = OPS - {"add", "remove_track", "add_track"}


LABELS = dict(
    split="分割片段",
    move_key="移动关键帧",
    set="调整属性",
    trim="裁剪片段",
    delete="删除片段",
    ripple="波纹删除",
    duplicate="复制片段",
    batch="批量编辑",
    detach="分离音频",
    join="合并音画",
    key="添加关键帧",
    unkey="移除关键帧",
    curve="插值曲线",
    interval="区间曲线",
    speed="变速",
    reverse="倒放",
    freeze="定格",
    ramp="曲线变速",
    effect_add="添加效果",
    effect_enable="切换效果",
    effect_move="移动效果",
    effect_remove="删除效果",
    effect_param="效果参数",
    effect_reset="恢复效果",
    transition="转场",
    framing="画面裁切",
    mark="入出点",
    point="工程标记",
    captions="字幕轨道",
    aspect="工程设置",
    crossfade="交叉淡化",
    fade="音频淡化",
    track_audio="轨道声音",
    layer="添加图层",
    look="滤镜模板",
    layer_style="图层样式",
    nest="预合成",
    expand="展开复合片段",
    anchor="锚点",
    matte="遮罩",
    roll="滚动编辑",
    ripple_trim="波纹裁剪",
    magnetic_move="磁性移动",
    close_gaps="消除空隙",
    template="套用模板",
)
FIELDS = dict(
    core.CHANNELS,
    x="水平位置",
    y="垂直位置",
    length="时长",
    track="轨道",
    start="起点",
    src="源起点",
    frame="帧",
    intro="入场时长",
    outro="出场时长",
    exit="出场",
    entrance="入场",
    style="文字效果",
    color="颜色",
    pitch="音高",
    sound="音色",
    size="字号",
    text="文字",
    value="目标值",
    kind="类型",
    indices="片段编号",
    left="左边界",
    right="右边界",
    type_id="效果",
    action="操作",
    mode="模式",
    fps="帧率",
    channel="通道",
    lane="字幕轨",
)


def describe(before, args):
    import creative

    op = args["op"]
    index = args.get("i", 0)
    target = (
        before[index]
        if 0 <= index < len(before)
        and op
        not in {
            "aspect",
            "captions",
            "point",
            "mark",
            "layer",
            "track_audio",
            "crossfade",
            "close_gaps",
            "nest",
            "transition",
            "batch",
        }
        else {}
    )
    label = LABELS[op]
    if op=="point" and args.get("action")=="beats":
        label=f"添加节拍标记 · {len(args['frames'])} 个候选"
    if target:
        label += f"   ·   片段 {index + 1}   T{target['track'] + 1}"

    def fmt(k, v):
        if k == "look":
            if not v:
                return "无"
            return f"{creative.LOOKS[v['id']][0]} {v['strength']}%"
        if k == "track":
            return "T" + str(v + 1)
        if k == "indices":
            return "、".join(str(j + 1) for j in v)
        if k in ("scale", "opacity", "gain", "contrast", "saturation"):
            return f"{v}%"
        if k in ("length", "start", "intro", "outro", "frame"):
            return f"{v} 帧"
        table = {
            "kind": core.native.KINDS,
            "entrance": creative.MOTIONS,
            "exit": creative.EXITS,
            "style": creative.STYLES,
            "sound": creative.SOUNDS,
        }.get(k, {})
        return (
            table.get(v, v) if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        )

    parts = []
    for key, v in args.items():
        if key in ("op", "i"):
            continue
        if op == "look":
            key = "look"
        value = fmt(key, v)
        if key in target or key == "look":
            value = f"{fmt(key, target.get(key))} → {value}"
        parts.append((FIELDS.get(key, key) + "   " if key != "look" else "") + value)
    return label + ("\n      " + "\n      ".join(parts) if parts else "")


class WindowSession(Session):
    def __init__(self, w, revision):
        self.doc = w.d
        self._configure(True, False, (), None, None, None, ())
        self.templates = w.templates
        self.revision = revision
        self.locked = set(w.line.locked)
        self.descriptions = []

    def verify(self, revision):
        if type(revision) is not int or revision != self.revision:
            raise ValueError("窗口内容、选区或播放头已变化，请重新查询")

    def check_step(self, before, updated, args):
        self.guard(before, updated, args["op"])
        self.descriptions.append(describe(before, args))

    def guard(self, before, updated, op):
        if op not in ALLOWED or core.track_count(before) != core.track_count(updated):
            raise ValueError("实时模式不允许改变轨道数量")
        if self.locked:

            def locked(doc):
                return (
                    [c for c in doc if c["track"] in self.locked],
                    set(getattr(doc, "mute", [])) & self.locked,
                    set(getattr(doc, "solo", [])) & self.locked,
                )

            if locked(before) != locked(updated):
                raise PermissionError("计划会改变锁定轨道，请检查目标")


class Connection(QDialog):
    def __init__(self, bridge):
        super().__init__(bridge.w)
        self.setWindowTitle("本机 Agent 连接")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.bridge = bridge
        self.setFixedWidth(500)
        col = QVBoxLayout(self)
        col.setContentsMargins(16, 16, 16, 16)
        col.setSpacing(12)
        self.state = text("", "section")
        col.addWidget(self.state)
        col.addWidget(
            text(
                "允许持有连接码的本机程序查询当前工程的片段参数、选区和播放头。每次修改都需你在此窗口确认。"
            )
        )
        self.code = QLineEdit()
        self.code.setReadOnly(True)
        self.code.setAccessibleName("本次连接码")
        self.copy = button(
            "复制连接码", lambda: QApplication.clipboard().setText(self.bridge.code)
        )
        row = QHBoxLayout()
        col.addLayout(row)
        row.addWidget(self.code)
        row.addWidget(self.copy)
        col.addWidget(
            text("仅向可信的本机 Agent 提供连接码。切换工程或退出时自动断开。", "muted")
        )
        row = QHBoxLayout()
        col.addLayout(row)
        self.closeBtn = button("关闭窗口", self.accept)
        row.addStretch()
        row.addWidget(self.closeBtn)
        self.toggle = button("", self.change, True)
        row.addWidget(self.toggle)
        self.sync()

    def sync(self):
        code = self.bridge.code
        self.state.setText("连接已开启   ·   当前工程" if code else "连接已关闭")
        self.code.setText(code)
        self.code.setPlaceholderText("开启后生成本次连接码")
        self.copy.setEnabled(bool(code))
        self.toggle.setText("断开连接" if code else "开启连接")
        self.closeBtn.setFocus()

    def change(self):
        if self.bridge.code:
            self.bridge.stop()
        elif not self.bridge.start():
            self.state.setText("无法开启，请关闭窗口后重试")
            return
        self.sync()


class Review(QDialog):
    def __init__(self, w, doc, steps, undo, descriptions):
        super().__init__(w)
        self.w = w
        self.doc = doc
        self.setWindowTitle("本机 Agent · 确认修改")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFixedSize(814, 422)
        col = QVBoxLayout(self)
        col.setContentsMargins(16, 16, 16, 16)
        col.setSpacing(10)
        old, new = core.duration(w.d), core.duration(doc)
        title = "撤销上一次 Agent 修改" if undo else f"核对 {len(steps)} 步修改"
        col.addWidget(
            text(
                f"{title}      ·      {len(w.d)} → {len(doc)} 个片段      ·      {old} → {new} 帧",
                "section",
            )
        )
        content = QHBoxLayout()
        col.addLayout(content)
        left = QVBoxLayout()
        content.addLayout(left)
        left.setSpacing(10)
        self.image = preview(432, 243)
        left.addWidget(self.image)
        row = QHBoxLayout()
        left.addLayout(row)
        self.compare = button("按住看原画面", lambda: None)
        self.compare.pressed.connect(lambda: self.render(True))
        self.compare.released.connect(lambda: self.render(False))
        self.compare.setEnabled(bool(old))
        row.addWidget(self.compare)
        row.addStretch()
        row.addWidget(text("预览帧"))
        self.frame = number(
            "预览帧", 0, max(0, max(old, new) - 1), min(w.f, max(0, new - 1)), " 帧"
        )
        self.frame.setEnabled(bool(new or old))
        self.compare.setFixedHeight(26)
        row.addWidget(self.frame)
        left.setContentsMargins(0, 0, 0, 0)
        self.details = QPlainTextEdit()
        self.details.setAccessibleName("逐步操作详情")
        self.details.setReadOnly(True)
        self.details.setFixedHeight(243)
        lines = []
        for i, step in enumerate(steps, 1):
            args = {k: v for k, v in step.items() if k != "op"}
            lines.append(
                f"{i:02}   {step['op']}\n"
                + json.dumps(args, ensure_ascii=False, indent=2)
            )
        self.summary = "\n\n".join(
            f"{i:02}    {line}" for i, line in enumerate(descriptions, 1)
        )
        self.raw = "\n\n".join(lines)
        self.details.setPlainText(self.summary)
        right = QVBoxLayout()
        content.addLayout(right, 1)
        right.setSpacing(10)
        heading = QHBoxLayout()
        right.addLayout(heading)
        heading.addWidget(text("将撤销以下操作" if undo else "操作明细", "section"))
        heading.addStretch()
        self.switch = button("原始参数", self.swap)
        self.switch.setFixedHeight(26)
        heading.addWidget(self.switch)
        right.addWidget(self.details, 1)
        self.info = text("", "muted")
        col.addWidget(self.info)
        bottom = QHBoxLayout()
        col.addLayout(bottom)
        notice = text("仅修改当前时间轴，不写入工程文件。", "muted")
        notice.setWordWrap(False)
        bottom.addWidget(notice)
        bottom.addStretch()
        self.cancelBtn = button("拒绝", self.reject)
        bottom.addWidget(self.cancelBtn)
        self.allow = button("确认撤销" if undo else "应用全部", self.accept, True)
        bottom.addWidget(self.allow)
        self.cancelBtn.setFocus()
        self.frame.valueChanged.connect(lambda: self.render(False))
        self.render(False)

    def swap(self):
        raw = self.switch.text() == "原始参数"
        self.switch.setText("中文摘要" if raw else "原始参数")
        self.details.setPlainText(
            ("原始编号从 0 开始\n\n" + self.raw) if raw else self.summary
        )

    def render(self, original):
        self.w.cancel("livePreview")
        doc = self.w.d if original else self.doc
        frame = self.frame.value()
        self.allow.setEnabled(False)
        self.info.setText("正在合成…")

        def ready(data=None):
            if data is not None:
                pix = QPixmap()
                if not pix.loadFromData(data):
                    failed()
                    return
                show_image(self.image, pix)
            self.info.setText(
                ("修改前" if original else "修改后")
                + f"   ·   第 {frame} 帧   ·   单帧预览"
            )
            self.allow.setEnabled(not original)

        def failed(*_):
            self.image.setText("无法合成")
            self.info.setText("请检查素材或插件授权，拒绝后可重新提交。")

        if frame >= core.duration(doc):
            self.image.setText("此帧无内容")
            ready()
            return
        try:
            self.w.job(
                "livePreview", core.command(doc, "-", 270, frame, 1), ready, failed
            )
        except (ValueError, OSError):
            failed()

    def done(self, code):
        self.w.cancel("livePreview")
        super().done(code)


class Bridge(QObject):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self.connect_one)
        self.code = ""
        self.clients = set()
        self.review = None
        self.last = None
        self.source = None

    def settings(self):
        dlg = Connection(self)
        dlg.open()
        return dlg

    def start(self):
        if self.code:
            return True
        code = secrets.token_hex(16)
        if not self.server.listen(endpoint(code)):
            return False
        self.code = code
        self.revision = secrets.randbits(45)
        self.w.agentAction.setText("本机 Agent 连接 · 已开启…")
        self.w.note("本机 Agent 连接已开启 · 在编辑菜单中断开")
        return True

    def stop(self):
        if not self.code:
            return
        self.code = ""
        self.server.close()
        if self.review:
            self.review.reject()
        for sock in list(self.clients):
            sock.abort()
        self.last = self.source = None
        self.w.agentAction.setText("本机 Agent 连接…")
        self.w.note("本机 Agent 连接已关闭")

    def connect_one(self):
        while self.server.hasPendingConnections():
            self.attach(self.server.nextPendingConnection())

    def attach(self, sock):
        if len(self.clients) >= 4 or not self.code:
            sock.abort()
            sock.deleteLater()
            return
        self.clients.add(sock)
        sock.setReadBufferSize(LIMIT + 1)
        timer = QTimer(sock)
        timer.setSingleShot(True)
        pending = True

        def close():
            self.clients.discard(sock)
            timer.stop()
            if self.review and self.review.client is sock:
                self.review.reject()
            sock.deleteLater()

        def expire():
            if self.review and self.review.client is sock:
                self.review.reject()
            else:
                sock.abort()

        def receive():
            nonlocal pending
            if not pending:
                return
            if sock.bytesAvailable() > LIMIT:
                sock.abort()
                return
            if not sock.canReadLine():
                return
            pending = False
            timer.start(120000)
            try:
                msg = json.loads(
                    bytes(sock.readLine()), object_pairs_hook=unique_fields
                )
                result = self.dispatch(sock, msg)
                if result is not None:
                    self.reply(sock, result)
            except (ValueError, PermissionError) as exc:
                self.reply(sock, error=str(exc)[:180])
            except Exception:
                self.reply(sock, error="请求格式无效或当前工程无法处理")

        timer.timeout.connect(expire)
        timer.start(5000)
        sock.disconnected.connect(close)
        sock.readyRead.connect(receive)
        receive()

    def reply(self, sock, result=None, error=None):
        if sock not in self.clients or sock.state() != QLocalSocket.ConnectedState:
            return
        data = dict(ok=False, error=error) if error else dict(ok=True, result=result)
        raw = json.dumps(data, ensure_ascii=False).encode() + b"\n"
        if len(raw) > 8388608:
            raw = b'{"ok":false,"error":"Result too large"}\n'
        sock.write(raw)
        sock.disconnectFromServer()

    def sync(self):
        w = self.w
        state = (sorted(w.selection()), sorted(w.line.locked), w.f, id(w.templates))
        if self.source is not w.d or state != getattr(self, "state", None):
            self.source = w.d
            self.state = state
            self.revision += 1
        return self.revision

    def can_undo(self):
        return bool(
            self.last
            and self.w.d is self.last[0]
            and self.w.undo
            and self.w.undo[-1] is self.last[1]
        )

    def dispatch(self, sock, msg):
        w = self.w
        if not self.code or not isinstance(msg, dict):
            raise ValueError("无效请求")
        if (
            self.review
            or QApplication.activeModalWidget()
            or w.line.drag
            or w.view.origin
            or w.playing
            or "export" in w.jobs
        ):
            raise ValueError("请先结束播放、拖动、导出或对话框操作")
        action = msg.get("action")
        revision = self.sync()
        session = WindowSession(w, revision)
        if action in ("inspect", "catalog") and msg.keys() == {"action"}:
            data = session.catalog() if action == "catalog" else session.inspect()
            data.update(
                live=True,
                operations=sorted(ALLOWED),
                revision=revision,
                playhead=w.f,
                selection=sorted(w.selection()),
                locked=sorted(w.line.locked),
                undo=int(self.can_undo()),
                requires_approval=True,
            )
            return data
        session.verify(msg.get("revision"))
        undo = action == "undo"
        if undo and msg.keys() == {"action", "revision"}:
            if not self.can_undo():
                raise ValueError("上一步不是本次连接提交的修改")
            doc = self.last[1][0]
            session.guard(w.d, doc, "set")
            descriptions = self.last[3]
            steps = self.last[2]
        elif action == "run" and msg.keys() == {
            "action",
            "revision",
            "steps",
            "dry_run",
        }:
            steps = msg["steps"]
            if type(msg["dry_run"]) is not bool:
                raise ValueError("dry_run 需要布尔值")
            if not isinstance(steps, list) or any(
                not isinstance(s, dict)
                or not isinstance(s.get("op"), str)
                or s["op"] not in ALLOWED
                for s in steps
            ):
                raise ValueError("实时模式仅接受目录内的操作")
            result = session.transaction(revision, steps, False)
            doc = session.doc
            descriptions = session.descriptions
            if msg["dry_run"]:
                return dict(result, dry_run=True, revision=revision, changed=doc != w.d)
            if doc == w.d:
                raise ValueError("没有需要应用的变化")
        else:
            raise ValueError("不支持此请求")
        dlg = Review(w, doc, steps, undo, descriptions)
        dlg.client = sock
        self.review = dlg

        def finish(code):
            self.review = None
            if (
                not code
                or not self.code
                or sock not in self.clients
                or sock.state() != QLocalSocket.ConnectedState
            ):
                self.reply(sock, error="已拒绝或连接已关闭")
                return
            if (
                revision != self.sync()
                or w.playing
                or w.line.drag
                or w.view.origin
                or (undo and not self.can_undo())
            ):
                self.reply(sock, error="窗口已变化，请重新查询")
                return
            if undo:
                w.history(w.undo, w.redo)
                self.last = None
            else:
                saved = w.state()
                w.undo.append(saved)
                w.undo = w.undo[-100:]
                w.redo.clear()
                w.multi.clear()
                w.keySet.clear()
                w.d = doc
                self.last = (doc, saved, steps, descriptions)
                w.commit(w.f)
            w.note(
                "已撤销 Agent 方案" if undo else "已应用 Agent 方案 · " + w.hint("undo", "整组撤销")
            )
            self.reply(
                sock,
                dict(
                    revision=self.sync(),
                    frames=core.duration(w.d),
                    clips=len(w.d),
                    dry_run=False,
                ),
            )

        dlg.finished.connect(finish)
        dlg.open()

"""Synthetic local media, real Qt editor, deterministic provider replies; no cloud calls."""

from copy import deepcopy
import json
import subprocess
import unittest
from unittest.mock import Mock

import av
from PySide6.QtCore import QTimer, Qt, QObject, Signal, QUrl
from PySide6.QtNetwork import (
    QNetworkReply,
    QNetworkRequest,
    QTcpServer,
    QHostAddress,
    QNetworkProxy,
)
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import ai_edit as ai
import ai_provider as api
import core
import effects
from bench_seek import wait
from test_v031 import EditorFixture
from test_workspace import capture


def response(data, reason="stop"):
    return json.dumps(
        {
            "choices": [
                {"finish_reason": reason, "message": {"content": json.dumps(data)}}
            ]
        }
    ).encode()


class Reply(QObject):
    readyRead = Signal()
    finished = Signal()

    def __init__(self, data, status=200):
        super().__init__()
        self.data = data
        self.status = status
        self.aborted = False

    def setReadBufferSize(self, size):
        self.size = size

    def bytesAvailable(self):
        return len(self.data)

    def abort(self):
        self.aborted = True
        self.finished.emit()

    def attribute(self, key):
        return self.status

    def readAll(self):
        return self.data

    def error(self):
        return QNetworkReply.NoError


class Revision(EditorFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        path = cls.root / "voice.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "aevalsrc=0.55*sin(2*PI*440*t)*between(t\\,0.4\\,1.2)+0.4*sin(2*PI*400*t)*between(t\\,2.5\\,3.5):s=48000:d=4",
                str(path),
            ],
            check=True,
        )
        cls.voice = core.probe(path)

    def test_order_limits(self):
        doc = [dict(self.clip, start=90, track=2), dict(self.clip, start=0, track=1)]
        self.assertEqual(ai.targets(doc, {0, 1}, set()), (1, 0))
        for selection, locked in [({0}, {2}), (set(), set()), (set(range(25)), set())]:
            with self.assertRaises(ValueError):
                ai.targets(doc, selection, locked)
        with self.assertRaises(ValueError):
            ai.targets([dict(self.clip, group=1)], {0}, set())

    def test_batch_render(self):
        original = [dict(self.clip, length=60, start=5)]
        plan = {
            "steps": [
                dict(op="trim", clip=1, head=2, tail=2),
                dict(op="speed", clip=1, value=200),
                dict(op="set", clip=1, values=dict(gain=75, contrast=105)),
                dict(
                    op="animate",
                    clip=1,
                    field="motion",
                    points=[[0, 0, 0], [21, 50, 10]],
                    mode="smooth",
                ),
                dict(op="effect", clip=1, type="ffmpeg.gblur", params={"sigma": 7}),
                dict(op="sequence", shots=[[1, 0, 8], [1, 16, 24]]),
            ]
        }
        result = ai.propose(original, (0,), plan)
        a, b = result.document
        self.assertEqual([a["start"], a["src"], b["start"], b["src"]], [7, 2, 15, 34])
        self.assertEqual(core.position(b, 20), (50, 10))
        self.assertEqual(b["gain"], 75)
        self.assertEqual(list(effects.filters(a)), ["gblur=sigma=7"])
        path = self.root / "combined.mp4"
        subprocess.run(core.export_args(result.document, path, 720), check=True)
        with av.open(str(path)) as movie:
            self.assertTrue(movie.streams.audio)
            self.assertEqual(len(list(movie.decode(video=0))), 23)
        saved = self.root / "combined.lilier"
        core.save(saved, result.document)
        self.assertEqual(core.unpack(json.loads(saved.read_text())), result.document)
        self.assertEqual(original[0]["length"], 60)

    def test_forbidden_or_invalid_models(self):
        doc = [self.clip]
        frozen = deepcopy(doc)
        good = dict(op="set", clip=1, values={"gain": 0})
        for step in [
            dict(op="delete", clip=1),
            dict(op="export", clip=1),
            dict(op="relink", clip=1),
            dict(op="set", clip=1, values={"track": 1}),
            dict(op="set", clip=True, values={"gain": 0}),
            dict(op="set", clip=2, values={"gain": 10}),
            dict(op="set", clip=1, values={"opacity": False}),
            dict(op="effect", clip=1, type="ffmpeg.gblur", params={"sigma": 22}),
            dict(op="effect", clip=1, type="untrusted", params={}),
            dict(op="trim", clip=1, head=-1, tail=0),
            dict(op="speed", clip=1, value=401),
            dict(op="speed", clip=1, value=35, cmd="no"),
            dict(
                op="animate",
                clip=1,
                field="scale",
                mode="smooth",
                points=[[1, 100], [1, 120]],
            ),
            dict(op="animate", clip=1, field=[], mode="smooth", points=[]),
            dict(op="sequence", shots=[[1, 0, 151]]),
            dict(op="sequence", shots=[[1, 0, 20]] * 81),
        ]:
            with self.assertRaises(ValueError, msg=step):
                ai.propose(doc, (0,), {"steps": [good, step]})
            self.assertEqual(doc, frozen)
        for plan in [
            None,
            [],
            {},
            dict(steps=[]),
            dict(steps=[good] * 97),
            dict(steps=[good], cmd="x"),
        ]:
            with self.assertRaises(ValueError):
                ai.propose(doc, (0,), plan)
        with self.assertRaises(ValueError):
            ai.propose(
                self.d,
                (0,),
                dict(steps=[dict(op="set", clip=1, values={"scale": 120})]),
            )

    def test_sequence_conflict_and_selection(self):
        doc = [dict(self.clip, length=30), dict(self.clip, start=50, length=30)]
        before = deepcopy(doc)
        for shots, indices in [
            ([[0, 0, 30], [0, 0, 30]], [0]),
            ([[0, 0, 10]], [0, 1]),
            ([[0, 0, 30]], [1]),
            ([[0, 0, 30]], [0, 0]),
        ]:
            with self.assertRaises(ValueError):
                core.edit(doc, "sequence", indices=indices, shots=shots)
        self.assertEqual(doc, before)
        res = ai.propose(
            doc,
            (0, 1),
            dict(steps=[dict(op="sequence", shots=[[2, 5, 20], [1, 10, 25]])]),
        )
        self.assertEqual(
            [(c["start"], c["src"]) for c in res.document], [(0, 5), (15, 10)]
        )
        multi = core.edit(doc, "set", 1, track=1)
        with self.assertRaises(ValueError):
            ai.propose(multi, (0, 1), ai.recipe("montage", multi, (0, 1), {}))

    def test_gap_source_phase(self):
        c = dict(self.clip, start=90, src=2, length=60, speed=150, phase=50)
        wave = bytes([137]) * 175 + bytes([128]) * 450 + bytes([137]) * 400
        self.assertEqual(ai.pauses(c, wave), [[14, 36]])
        self.assertFalse(ai.pauses(c, wave[:625]))
        self.assertFalse(ai.pauses(c, bytes([128]) * 1500))
        with self.assertRaises(ValueError):
            ai.recipe("pauses", [c], (0,), {})

    def test_scene_analysis(self):
        path = self.root / "scenes.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=160x90:r=30:d=1[a];color=white:s=160x90:r=30:d=1[b];color=red:s=160x90:r=30:d=1[c];[a][b][c]concat=n=3:v=1:a=0",
                "-c:v",
                "libx264",
                str(path),
            ],
            check=True,
        )
        clip = dict(core.probe(path), src=5, start=12, length=80)
        w = self.window([clip])
        w.aiAction.trigger()
        dlg = w.assistant
        dlg.mode.setCurrentIndex(dlg.mode.findData("scenes"))
        dlg.generate.click()
        self.assertTrue(dlg.pending)
        dlg.discard.click()
        self.assertFalse(dlg.pending or w.undo)
        dlg.generate.click()
        wait(lambda: not dlg.pending)
        self.assertIsNotNone(dlg.proposal, dlg.status.text())
        self.assertEqual(
            [(c["src"], c["length"]) for c in dlg.proposal.document],
            [(5, 25), (30, 30), (60, 25)],
        )
        dlg.steps.setCurrentRow(1)
        self.assertEqual(dlg.slider.value(), 37)
        wait(lambda: all(not i.pixmap().isNull() for i in dlg.images))
        capture(dlg, f"037-scenes-{w.devicePixelRatio()}")
        dlg.discard.click()
        dlg.mode.setCurrentIndex(dlg.mode.findData("OpenAI"))
        dlg.provider.manager = Mock()
        dlg.key.setText("synthetic-test-key")
        dlg.prompt.setPlainText("镜头紧排")
        dlg.analyze.setChecked(True)
        fake = Reply(response(ai.split_scenes(clip, [25, 55])))
        dlg.provider.manager.post.return_value = fake
        timer = QTimer(dlg)

        def confirm():
            review = QApplication.activeModalWidget()
            if hasattr(review, "details"):
                review.accept()

        timer.timeout.connect(confirm)
        timer.start(40)
        dlg.generate.click()
        wait(lambda: dlg.provider.manager.post.called or not dlg.pending)
        timer.stop()
        data = json.loads(dlg.provider.manager.post.call_args.args[1])
        self.assertEqual(
            json.loads(data["messages"][1]["content"])["timeline"]["clips"][0]["cuts"],
            [25, 55],
        )
        fake.finished.emit()
        dlg.applyBtn.click()
        self.assertEqual([c["start"] for c in w.d], [12, 37, 67])
        self.assertEqual(len(w.undo), 1)

    def test_silence_from_real_wave(self):
        w = self.window([self.voice])
        wait(lambda: bool(w.waves))
        w.aiAction.trigger()
        dlg = w.assistant
        dlg.mode.setCurrentIndex(dlg.mode.findData("pauses"))
        dlg.generate.click()
        self.assertIsNotNone(dlg.proposal, dlg.status.text())
        a, b = dlg.proposal.document
        self.assertTrue(39 <= a["length"] <= 42)
        self.assertTrue(69 <= b["src"] <= 72)
        self.assertEqual(a["length"], b["start"])
        self.assertEqual(b["src"] + b["length"], self.voice["length"])
        self.assertFalse(w.undo)
        dlg.applyBtn.click()
        self.assertEqual(len(w.d), 2)
        self.assertEqual(w.selection(), {0, 1})
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, [self.voice])

    def test_duck(self):
        w = self.window([self.voice, dict(self.clip, track=1)])
        w.selectAllClips()
        wait(lambda: self.voice["path"] in w.waves)
        w.aiAction.trigger()
        dlg = w.assistant
        dlg.mode.setCurrentIndex(dlg.mode.findData("duck"))
        dlg.generate.click()
        self.assertIsNotNone(dlg.proposal, dlg.status.text())
        dlg.applyBtn.click()
        self.assertEqual(w.d[0], self.voice)
        self.assertEqual(
            [core.value_at(w.d[1], x, "gain") for x in [0, 20, 57, 90, 144]],
            [100, 25, 100, 25, 100],
        )
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.selection(), {0, 1})
        args = core.command(w.d, "-", 360, 0, 2, preview=True)
        self.assertIn("eval=frame", args[args.index("-filter_complex") + 1])

    def test_network_allowlist(self):
        doc = [dict(self.clip, private="DO NOT SEND")]
        summary = ai.summary(doc, (0,), 36, {})
        for provider, (url, model) in api.PROVIDERS.items():
            req, body = api.request_data(
                provider, model, "synthetic-test-key", "测试", summary
            )
            self.assertEqual(req.url().toString(), url)
            self.assertTrue(req.url().scheme() == "https")
            self.assertEqual(
                req.attribute(QNetworkRequest.RedirectPolicyAttribute),
                QNetworkRequest.ManualRedirectPolicy,
            )
            self.assertNotIn(b"synthetic-test-key", body)
            self.assertNotIn(b"DO NOT SEND", body)
            self.assertNotIn(b".mp4", body)
            self.assertEqual(
                bytes(req.rawHeader("Authorization")), b"Bearer synthetic-test-key"
            )
            data = json.loads(body)
            self.assertEqual(data["response_format"], {"type": "json_object"})
            if provider == "OpenAI":
                self.assertFalse(data["store"])
            else:
                self.assertEqual(data["thinking"]["type"], "disabled")
        for key, prompt in [
            ("bad\nheader", "hello"),
            ("synthetic-test-key", "synthetic-test-key"),
            ("synthetic-test-key", ""),
            ("synthetic-test-key", "x" * 1501),
        ]:
            with self.assertRaises(ValueError):
                api.request_data("OpenAI", "model", key, prompt, summary)

    def test_loopback_transport(self):
        server = QTcpServer()
        self.addCleanup(server.close)
        self.assertTrue(server.listen(QHostAddress.LocalHost, 0))
        plan = dict(steps=[dict(op="set", clip=1, values=dict(contrast=105))])
        received = bytearray()
        body = response(plan)

        def accept():
            client = server.nextPendingConnection()

            def read():
                received.extend(bytes(client.readAll()))
                if not received.endswith(b"{}"):
                    return
                client.write(
                    f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                    + body[:12]
                )

                def finish():
                    client.write(body[12:])
                    client.disconnectFromHost()

                QTimer.singleShot(20, finish)

            client.readyRead.connect(read)
            read()

        server.newConnection.connect(accept)
        p = api.Planner(None)
        p.manager.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.addCleanup(p.stop)
        replies = []
        p.ready.connect(replies.append)
        p.failed.connect(replies.append)
        req = QNetworkRequest(QUrl(f"http://127.0.0.1:{server.serverPort()}/test"))
        req.setRawHeader(b"Content-Type", b"application/json")
        p.send(req, b"{}")
        wait(lambda: bool(replies), 3000)
        self.assertEqual(replies, [plan])
        self.assertTrue(received.startswith(b"POST /test "))
        self.assertFalse(p.timer.isActive())

    def test_layout_matrix(self):
        w = self.window([self.clip])
        w.seek(36)
        for width, height in [(1366, 768), (1920, 1080), (2560, 1440)]:
            w.setFixedSize(width, height)
            w.aiAction.trigger()
            dlg = w.assistant
            dlg.mode.setCurrentIndex(dlg.mode.findData("OpenAI"))
            QTest.qWait(100)
            self.assertEqual(w.f, 36)
            self.assertTrue(dlg.rect().contains(dlg.applyBtn.geometry()))
            for item in (dlg.privacy, dlg.info):
                self.assertGreaterEqual(
                    item.height(), item.heightForWidth(item.width())
                )
            capture(dlg, f"037-layout-{width}-{w.devicePixelRatio()}")
            dlg.reject()
            QTest.qWait(60)

    def test_montage(self):
        d = [dict(self.clip, start=155, length=45), self.clip]
        ids = ai.targets(d, {0, 1}, set())
        result = ai.propose(d, ids, ai.recipe("montage", d, ids, {}))
        self.assertEqual(
            [(c["start"], c["src"], c["length"]) for c in result.document],
            [(60, 0, 45), (0, 45, 60)],
        )
        self.assertEqual(core.duration(result.document), 105)

    def test_provider_failure_cancel(self):
        p = api.Planner(None)
        errors = []
        plans = []
        p.failed.connect(errors.append)
        p.ready.connect(plans.append)
        p.manager = Mock()
        for status, body in [
            (401, b"fake-sensitive-detail"),
            (302, b"redirect"),
            (200, b"invalid"),
            (200, b"{}"),
            (200, response({}, "length")),
            (200, b"x" * (api.LIMIT + 1)),
        ]:
            old = len(errors)
            reply = Reply(body, status)
            p.manager.post.return_value = reply
            p.send(None, b"")
            reply.readyRead.emit()
            reply.finished.emit()
            self.assertEqual(len(errors), old + 1)
            self.assertNotIn("fake-sensitive-detail", errors[-1])
        for timed_out in (True, False):
            reply = Reply(response({"steps": []}))
            p.manager.post.return_value = reply
            p.send(None, b"")
            if timed_out:
                p.timer.timeout.emit()
            else:
                p.stop()
            reply.finished.emit()
            self.assertTrue(reply.aborted)
            self.assertFalse(plans)

    def test_local_gui(self):
        w = self.window([self.clip])
        w.seek(36)
        QTest.keyClick(w.line, Qt.Key_I, Qt.ControlModifier | Qt.AltModifier)
        wait(lambda: w.assistant and w.assistant.isVisible())
        dlg = w.assistant
        ratio = w.devicePixelRatio()
        capture(w, f"037-editor-{ratio}")
        QTest.mouseClick(dlg.generate, Qt.LeftButton)
        wait(lambda: all(not i.pixmap().isNull() for i in dlg.images))
        self.assertFalse(w.undo)
        self.assertEqual(w.d, [self.clip])
        dlg.steps.setCurrentRow(1)
        self.assertEqual(dlg.slider.value(), 15)
        dlg.slider.setValue(6)
        wait(lambda: all(not i.pixmap().isNull() for i in dlg.images))
        self.assertNotEqual(
            dlg.images[0].pixmap().toImage(), dlg.images[1].pixmap().toImage()
        )
        QTest.mouseMove(dlg.applyBtn)
        QTest.qWait(100)
        capture(dlg, f"037-preview-{ratio}")
        QTest.mousePress(dlg.applyBtn, Qt.LeftButton)
        capture(dlg, f"037-press-{ratio}")
        QTest.mouseRelease(dlg.applyBtn, Qt.LeftButton)
        self.assertEqual(w.f, 36)
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(core.value_at(w.d[0], 149, "scale"), 112)
        wait(lambda: QApplication.activeWindow() is w and w.line.hasFocus(), 2000)
        QTest.keyClick(w.line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w.d, [self.clip])
        w.history(w.redo, w.undo)
        self.assertIn("scale", w.d[0]["keys"])

    def test_empty_lock_stale(self):
        w = self.window([])
        w.aiAction.trigger()
        dlg = w.assistant
        self.assertFalse(dlg.generate.isEnabled())
        dlg.reject()
        w.replace([self.clip], None, [self.clip])
        w.aiAction.trigger()
        dlg.generate.click()
        source = w.d
        plan = dlg.proposal
        w.line.lockTrack(0)
        self.assertFalse(dlg.applyBtn.isEnabled())
        with self.assertRaises(ValueError):
            w.apply_proposal(source, (0,), plan)
        w.line.lockTrack(0)
        w.apply("set", gain=53)
        with self.assertRaises(ValueError):
            w.apply_proposal(source, (0,), plan)
        self.assertEqual(w.d[0]["gain"], 53)
        dlg.reject()

    def test_remote_gui_no_network(self):
        w = self.window([self.clip])
        w.seek(36)
        w.aiAction.trigger()
        dlg = w.assistant
        dlg.provider.manager = Mock()
        for provider in api.PROVIDERS:
            dlg.mode.setCurrentIndex(dlg.mode.findData(provider))
            dlg.prompt.setFocus()
            QTest.keyClicks(dlg.prompt, "set gain to 70")
            self.assertFalse(w.playing or w.undo)
            self.assertEqual(len(w.d), 1)
            capture(dlg, f"037-provider-{provider}-{w.devicePixelRatio()}")
            dlg.key.setText("synthetic-test-key")
            for accepted in (False, True):

                def review():
                    box = QApplication.activeModalWidget()
                    capture(box, f"037-review-{provider}")
                    box.accept() if accepted else box.reject()

                QTimer.singleShot(100, review)
                reply = Reply(
                    response({"steps": [dict(op="set", clip=1, values={"gain": 70})]})
                )
                dlg.provider.manager.post.return_value = reply
                dlg.generate.click()
                self.assertEqual(dlg.pending, accepted)
                if accepted:
                    reply.finished.emit()
                    self.assertEqual(dlg.proposal.document[0]["gain"], 70)
                    self.assertEqual(w.d[0]["gain"], 100)
                    dlg.discard.click()
                    self.assertFalse(w.undo)
            dlg.prompt.clear()
        self.assertEqual(dlg.provider.manager.post.call_count, 2)
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertEqual(dlg.key.text(), "")

    def test_revise_proposal(self):
        w = self.window([self.clip])
        w.aiAction.trigger()
        dlg = w.assistant
        dlg.provider.manager = Mock()
        dlg.mode.setCurrentIndex(dlg.mode.findData("DeepSeek"))
        dlg.key.setText("synthetic-test-key")
        for i, level in enumerate((70, 85)):
            dlg.prompt.setPlainText("调整为" + str(level))
            QTimer.singleShot(100, lambda: QApplication.activeModalWidget().accept())
            plan = {"steps": [dict(op="set", clip=1, values={"gain": level})]}
            reply = Reply(response(plan))
            dlg.provider.manager.post.return_value = reply
            dlg.generate.click()
            request = json.loads(dlg.provider.manager.post.call_args.args[1])
            payload = json.loads(request["messages"][1]["content"])
            if i:
                self.assertEqual(payload["draft"]["steps"][0]["values"]["gain"], 70)
            else:
                self.assertNotIn("draft", payload)
            reply.finished.emit()
            if not i:
                dlg.revise.click()
                self.assertFalse(dlg.applyBtn.isEnabled())
        self.assertEqual(len(w.undo), 0)
        dlg.applyBtn.click()
        self.assertEqual(w.d[0]["gain"], 85)
        self.assertEqual(len(w.undo), 1)
        self.assertFalse(dlg.key.text() or dlg.draft)


if __name__ == "__main__":
    unittest.main()

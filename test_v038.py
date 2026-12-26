"""Synthetic, offline checks for transcript-based editing and audio review."""

import json
import subprocess
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtMultimedia import QMediaDevices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit

import core
import dialogue as speech
from bench_seek import wait
from dialogue_ui import open_dialogue
from test_v031 import EditorFixture
from test_v037 import Reply, response
from test_workspace import capture

SRT = """1
00:00:00,200 --> 00:00:01,000
先听一段声音。

2
00:00:01,100 --> 00:00:01,900
先听一段声音！

3
00:00:02,400 --> 00:00:03,200
再看这个镜头。

4
00:00:03,500 --> 00:00:04,800
保留最后一句。
テスト
""".encode("utf-8-sig")


class Revision(EditorFixture, unittest.TestCase):
    def load(self, dlg):
        path = self.root / "合成对白.srt"
        path.write_bytes(SRT)
        with patch(
            "dialogue_ui.QFileDialog.getOpenFileName", return_value=(str(path), "")
        ):
            QTest.mouseClick(dlg.load, Qt.LeftButton)
        self.assertEqual(len(dlg.cues), 4)
        QTest.qWait(65)

    def test_timebase_and_roundtrip(self):
        cues = speech.parse(SRT, self.clip)
        self.assertEqual(
            [(c.start, c.end) for c in cues], [(6, 30), (33, 57), (72, 96), (105, 144)]
        )
        self.assertEqual(speech.duplicates(cues), {0})
        shifted = dict(self.clip, src=18, speed=150, phase=50, length=50)
        local = speech.parse(SRT, shifted, True)
        self.assertEqual(
            [(c.start, c.end) for c in local], [(0, 8), (10, 26), (36, 50)]
        )
        self.assertEqual(speech.milliseconds(speech.stamp(108000)), 3600000)
        path = self.root / "roundtrip.srt"
        speech.write_srt(path, cues)
        self.assertEqual(speech.read_srt(path, self.clip, False), cues)
        saved = path.read_bytes()
        with self.assertRaises(FileExistsError):
            speech.write_srt(path, cues[:1])
        self.assertEqual(path.read_bytes(), saved)

    def test_bad_subtitles(self):
        for data in (
            b"",
            b"\xff",
            b"x" * (speech.MAX_BYTES + 1),
            b"invalid",
            SRT.replace(b"01,100", b"00,800"),
            SRT.replace(b"01,000", b"00,000"),
            SRT.replace(b"01,100", b"61,100"),
            SRT.replace(b"\n\n", b"\n"),
        ):
            with self.assertRaises(ValueError):
                speech.parse(data, self.clip)
        with self.assertRaises(ValueError):
            speech.parse(SRT, dict(self.clip, src=400), True)

    def test_ranges_and_remap(self):
        cues = speech.parse(SRT, self.clip)
        pieces = speech.ranges(cues, {1}, 150)
        self.assertEqual(pieces, [[0, 33], [57, 150]])
        self.assertEqual(
            [(c.start, c.end) for c in speech.remap(cues, pieces, 10)],
            [(16, 40), (58, 82), (91, 130)],
        )
        self.assertEqual(speech.ranges(cues, {1}, 150, True, 20), [[0, 33], [57, 150]])
        self.assertEqual(
            speech.ranges(cues, {1}, 150, True, 3), [[3, 33], [69, 99], [102, 147]]
        )
        with self.assertRaises(ValueError):
            speech.ranges(cues, set(range(4)), 150)
        with self.assertRaises(ValueError):
            speech.ranges(
                [speech.Cue(i * 3, i * 3 + 1, "a") for i in range(81)],
                set(),
                250,
                True,
                0,
            )

    def test_bad_advice(self):
        for answer in (
            {"omit": [True]},
            {"omit": [1, 1]},
            {"omit": [1, 2, 3, 4]},
            {"omit": [-1]},
            {"omit": [5]},
            {"omit": [], "op": "delete"},
            [],
            {},
            None,
        ):
            with self.assertRaises(ValueError):
                speech.decisions(answer, 4)
        self.assertEqual(speech.decisions({"omit": [2, 3]}, 4), {1, 2})

    def test_audio_render(self):
        c = dict(self.clip, src=8, start=20, length=90)
        a = core.edit([c], "sequence", indices=[0], shots=[[0, 0, 12], [0, 24, 60]])
        for length in [1, 15, 48]:
            args = core.command(a, "-", start=20, count=length, audition=True)
            self.assertNotIn("overlay", args[args.index("-filter_complex") + 1])
            pcm = subprocess.check_output(args)
            self.assertEqual(len(pcm), length * 6400)
            self.assertTrue(any(pcm))
        for clip, count in [(c, 601), (dict(c, gain=0), 5), (dict(c, audio=False), 5)]:
            with self.assertRaises(ValueError):
                core.command([clip], "-", start=20, count=count, audition=True)

    def test_restrictions(self):
        w = self.window([])
        self.assertIsNone(open_dialogue(w))
        w.replace([dict(self.clip, audio=False)], None, [])
        self.assertIsNone(open_dialogue(w))
        w.replace([self.clip], None, [])
        w.line.lockTrack(0)
        self.assertIsNone(open_dialogue(w))
        w.line.lockTrack(0)
        dlg = open_dialogue(w)
        self.load(dlg)
        dlg.repeat.click()
        w.apply("set", gain=44)
        dlg.applyBtn.click()
        self.assertIn("已变化", dlg.status.text())
        self.assertEqual(len(w.undo), 1)
        self.assertEqual(w.d[0]["gain"], 44)
        dlg.reject()

    def test_dialogue_flow(self):
        clip = dict(self.clip, start=12)
        before = deepcopy([clip])
        w = self.window([clip])
        w.seek(36)
        QTest.keyClick(w.line, Qt.Key_D, Qt.ControlModifier | Qt.AltModifier)
        wait(lambda: QApplication.activeModalWidget() is not None, 2000)
        dlg = QApplication.activeModalWidget()
        self.assertFalse(dlg.applyBtn.isEnabled())
        self.load(dlg)
        self.assertFalse(dlg.applyBtn.isEnabled())
        QTest.mouseMove(dlg.repeat)
        QTest.qWait(80)
        QTest.mousePress(dlg.repeat, Qt.LeftButton)
        capture(dlg, f"038-pressed-{w.devicePixelRatio()}")
        QTest.mouseRelease(dlg.repeat, Qt.LeftButton)
        self.assertEqual(dlg.omitted, {0})
        self.assertEqual(dlg.pieces, [[0, 6], [30, 150]])
        self.assertFalse(w.undo)
        dlg.list.setFocus()
        QTest.keyClick(dlg.list, Qt.Key_Space)
        self.assertEqual(dlg.omitted, set())
        dlg.previous.click()
        self.assertEqual(dlg.omitted, {0})
        dlg.compact.click()
        self.assertTrue(dlg.pad.isEnabled())
        dlg.list.setCurrentRow(2)
        QTest.qWait(90)
        capture(dlg, f"038-dialogue-{w.devicePixelRatio()}")
        path = self.root / "cut subtitles.srt"
        with patch(
            "dialogue_ui.QFileDialog.getSaveFileName", return_value=(str(path), "")
        ):
            dlg.export.click()
        self.assertEqual(speech.parse(path.read_bytes(), self.clip)[0].start, 15)
        dlg.applyBtn.click()
        self.assertEqual(len(w.undo), 1)
        self.assertEqual([c["src"] for c in w.d], [30, 69, 102])
        self.assertEqual([c["start"] for c in w.d], [12, 42, 72])
        self.assertEqual(w.f, 36)
        self.assertEqual(w.selection(), {0, 1, 2})
        wait(lambda: QApplication.activeWindow() is w and w.line.hasFocus(), 2000)
        QTest.keyClick(w.line, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(w.d, before)
        w.history(w.redo, w.undo)
        self.assertEqual(len(w.d), 3)

    def test_audio_device_and_cancel(self):
        w = self.window([self.clip])
        w.seek(36)
        dlg = open_dialogue(w)
        self.load(dlg)
        dlg.play.click()
        self.assertTrue(dlg.audio.active)
        dlg.stop.click()
        self.assertFalse(dlg.audio.active)
        self.assertNotIn("speechMix", w.jobs)
        dlg.repeat.click()
        dlg.preview.click()
        wait(lambda: dlg.audio.sink is not None or not dlg.audio.active, 4000)
        if not QMediaDevices.defaultAudioOutput().isNull():
            self.assertIsNotNone(dlg.audio.sink, dlg.status.text())
            wait(lambda: dlg.audio.sink and dlg.audio.sink.processedUSecs() > 0, 2500)
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertFalse(w.undo)
        self.assertEqual(w.f, 36)

    def test_mock_cloud(self):
        w = self.window([self.clip])
        w.aiAction.trigger()
        w.assistant.dialogueBtn.click()
        wait(lambda: hasattr(QApplication.activeModalWidget(), "list"))
        dlg = QApplication.activeModalWidget()
        self.load(dlg)
        dlg.provider.manager = Mock()
        dlg.repeat.click()
        for name in ("OpenAI", "DeepSeek"):
            dlg.mode.setCurrentText(name)
            self.assertFalse(dlg.key.text())
            QTest.qWait(80)
            capture(dlg, f"038-{name}-{w.devicePixelRatio()}")
            dlg.key.setText("synthetic-test-key")
            for action in ("cancel", "invalid", "apply"):
                previous = dlg.omitted.copy()
                calls = dlg.provider.manager.post.call_count

                def review(action=action):
                    box = QApplication.activeModalWidget()
                    capture(box, f"038-review-{w.devicePixelRatio()}")
                    box.reject() if action == "cancel" else box.accept()

                QTimer.singleShot(100, review)
                reply = Reply(
                    response({"omit": [88] if action == "invalid" else [1, 3]})
                )
                dlg.provider.manager.post.return_value = reply
                dlg.ask.click()
                if action == "cancel":
                    self.assertEqual(dlg.provider.manager.post.call_count, calls)
                    self.assertEqual(dlg.omitted, previous)
                    continue
                self.assertTrue(dlg.busy)
                body = dlg.provider.manager.post.call_args.args[1]
                self.assertNotIn(b".mp4", body)
                self.assertNotIn(b"synthetic-test-key", body)
                payload = json.loads(json.loads(body)["messages"][1]["content"])
                self.assertEqual(
                    payload["timeline"]["sentences"][0]["text"], "先听一段声音。"
                )
                reply.finished.emit()
                self.assertEqual(
                    dlg.omitted, previous if action == "invalid" else {0, 2}
                )
                self.assertFalse(w.undo)
        dlg.applyBtn.click()
        self.assertEqual(len(w.undo), 1)
        self.assertFalse(w.assistant.isVisible())

    def test_find_correct_and_revert(self):
        w = self.window([self.clip])
        w.seek(36)
        dlg = open_dialogue(w)
        self.load(dlg)
        dlg.find.setText("镜头")
        QTest.keyClick(dlg.find, Qt.Key_Return)
        self.assertEqual(dlg.list.currentRow(), 2)
        original = dlg.cues[2]

        def change():
            box = QApplication.activeModalWidget()
            box.findChild(QPlainTextEdit).setPlainText("这里是校对后的文字。")
            box.accept()

        QTimer.singleShot(65, change)
        dlg.correct.click()
        self.assertEqual(dlg.cues[2].text, "这里是校对后的文字。")
        self.assertEqual(dlg.cues[2].start, original.start)
        dlg.repeat.click()
        dlg.previous.click()
        self.assertFalse(dlg.omitted)
        dlg.previous.click()
        self.assertEqual(dlg.cues[2], original)
        self.assertFalse(w.undo)
        dlg.reject()

    def test_layout_and_empty(self):
        w = self.window([self.clip])
        w.seek(36)
        for width, height in ((1366, 768), (1920, 1080), (2560, 1440)):
            w.setFixedSize(width, height)
            dlg = open_dialogue(w)
            QTest.qWait(90)
            self.assertFalse(dlg.applyBtn.isEnabled())
            self.load(dlg)
            dlg.mode.setCurrentText("DeepSeek")
            dlg.resize(788, 540)
            QTest.qWait(80)
            self.assertEqual(dlg.width(), 788)
            self.assertEqual(dlg.height(), 540)
            self.assertTrue(dlg.rect().contains(dlg.applyBtn.geometry()))
            self.assertEqual(dlg.list.horizontalScrollBar().maximum(), 0)
            capture(dlg, f"038-narrow-{width}-{w.devicePixelRatio()}")
            dlg.reject()
            QTest.qWait(50)
        self.assertFalse(w.undo)

    def test_transcription_error_and_delivery(self):
        w = self.window([self.clip])
        dlg = open_dialogue(w)
        self.load(dlg)
        dlg.repeat.click()
        dlg.transcribed(b"invalid")
        self.assertEqual(dlg.omitted, {0})
        dlg.transcribed(SRT)
        self.assertFalse(dlg.omitted)
        with self.assertRaises(ValueError):
            speech.whisper_command(dict(self.clip, speed=125), "unused.bin")
        model = self.root / "synthetic.bin"
        model.write_bytes(b"not a whisper model")
        with patch(
            "dialogue_ui.QFileDialog.getOpenFileName", return_value=(str(model), "")
        ):
            dlg.transcribe.click()
            wait(lambda: not dlg.busy, 3000)
            self.assertIn("转写失败", dlg.status.text())
        self.assertEqual(len(dlg.cues), 4)
        self.assertFalse(w.undo)
        dlg.reject()

    def test_assistant_audition(self):
        w = self.window([self.clip])
        w.seek(36)
        w.aiAction.trigger()
        dlg = w.assistant
        self.assertFalse(dlg.listenBefore.isEnabled())
        dlg.generate.click()
        dlg.listenAfter.click()
        self.assertTrue(dlg.audio.active)
        dlg.slider.setValue(11)
        self.assertFalse(dlg.audio.active)
        dlg.listenBefore.click()
        dlg.stopAudio.click()
        self.assertFalse(dlg.audio.active)
        dlg.reject()
        self.assertFalse(w.undo)


if __name__ == "__main__":
    unittest.main()

"""Synthetic media only. Neural-model tests are opt-in with local verified weights."""

import json
import os
import subprocess
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import ai_provider
import audio_fx
import audio_ui
import canvas
import caption_tools
import core
import speech_tools
import speech_ui
import text_render
from basics_ui import open_captions
from bench_seek import wait
from preview import key_for, versions_for
from test_v031 import EditorFixture
from type_ui import LayoutPage


def run(args):
    return subprocess.check_output(args, timeout=35, **core.hidden())


def pcm(doc):
    return np.frombuffer(
        run(core.command(doc, "-", audition=True)), dtype="<i2"
    ).reshape(-1, 2)


def media(path, data):
    with wave.open(str(path), "wb") as f:
        f.setparams((2, 2, 48000, 0, "NONE", ""))
        f.writeframes(np.asarray(data, dtype="<i2").tobytes())
    return [core.probe(path)]


class AudioText(EditorFixture, unittest.TestCase):
    def test_audio_roundtrip(self):
        base = [self.clip]
        config = dict(
            audio_fx.settings({}),
            eq=[2, 0, -1, 4, 0],
            noise=10,
            voice="bright",
            tone="studio",
            balance=-100,
            pitch=1,
        )
        d = core.edit(base, "audio_fx", values=[config])
        self.assertNotIn("audio_fx", base[0])
        self.assertEqual(core.format_version(d), 18)
        self.assertEqual(
            d, core.check(core.unpack(json.loads(json.dumps(core.pack(d)))))
        )
        for invalid in (
            dict(config, noise=True),
            dict(config, trim=-361),
            dict(config, eq=[0]),
            dict(config, tone="bad"),
        ):
            with self.assertRaises(ValueError):
                core.edit(d, "audio_fx", values=[invalid])
        split = core.edit(d, "split", frame=24)
        self.assertEqual(split[1]["audio_fx"], config)
        detached = core.edit(d, "detach", track=1)
        self.assertNotIn("audio_fx", detached[0])
        self.assertEqual(core.edit(detached, "join", other=1)[0]["audio_fx"], config)
        signal = pcm(d)
        self.assertEqual(signal.shape, (240000, 2))
        self.assertGreater(np.std(signal[:, 0]), 100)
        self.assertLessEqual(abs(signal[:, 1]).max(), 1)
        self.assertEqual(core.edit(d, "audio_fx", values=[audio_fx.settings({})]), base)

    def test_timing_and_levels(self):
        samples = np.zeros((48000, 2))
        samples[[4800, 47000]] = 16000
        base = media(self.root / "脉冲.wav", samples)
        cleaned = pcm(
            core.edit(base, "audio_fx", values=[dict(audio_fx.settings({}), noise=8)])
        )
        self.assertEqual(len(cleaned), 48000)
        self.assertEqual(abs(cleaned[:24000, 0]).argmax(), 4800)
        self.assertEqual(abs(cleaned[24000:, 0]).argmax(), 23000)
        d = [self.clip]
        trim = audio_fx.correction(run(audio_fx.analyze(d, 0)), -16)
        self.assertGreater(trim, 0)
        shifted = pcm(
            core.edit(d, "audio_fx", values=[dict(audio_fx.settings({}), pitch=12)])
        )
        self.assertAlmostEqual(
            np.abs(np.fft.rfft(shifted[48000:96000, 0])).argmax(), 660, delta=3
        )
        self.assertEqual(len(shifted), 240000)
        with self.assertRaises(ValueError):
            audio_fx.correction(b"", -16)

    def test_noise_profiles(self):
        samples = np.random.default_rng(45).normal(0, 320, (96000, 2))
        d = media(self.root / "底噪.wav", samples)
        for profile in audio_fx.NOISE:
            processed = pcm(
                core.edit(
                    d,
                    "audio_fx",
                    values=[dict(audio_fx.settings({}), noise=16, profile=profile)],
                )
            )
            self.assertEqual(processed.shape, samples.shape)
            if profile == "room":
                self.assertLess(
                    np.std(processed[48000:]), np.std(samples[48000:]) * 0.45
                )

    def test_voice_presets(self):
        d = [dict(self.clip, length=22)]
        plain = pcm(d)
        for voice, tone in zip(list(audio_fx.VOICE)[1:], list(audio_fx.TONE)[1:]):
            out = pcm(
                core.edit(
                    d,
                    "audio_fx",
                    values=[dict(audio_fx.settings({}), voice=voice, tone=tone)],
                )
            )
            self.assertEqual(out.shape, plain.shape)
            self.assertGreater(np.std(out), 50)
            self.assertFalse(np.array_equal(plain, out))

    def test_caption_clock(self):
        s = np.zeros((48000, 2))
        s[12000:36000] = np.sin(np.arange(24000)[:, None] * 0.12) * 1900
        base = media(self.root / "停顿.wav", s)
        rows = [[0, 30, "停顿测试"]]
        clock = speech_tools.analyze_speech(base, rows, lambda *_: None, lambda: None)
        self.assertGreater(clock["0-30"][0], 1500)
        self.assertLess(clock["0-30"][-1], 8500)
        d = core.edit(
            base,
            "captions",
            rows=rows,
            style=[88, "white", 15, "reveal", "bubble", clock],
        )
        self.assertEqual(core.format_version(d), 18)
        self.assertEqual(d, core.check(core.unpack(core.pack(d))))
        versions = versions_for(d)
        self.assertNotEqual(
            key_for(d, 0, 1, 180, versions), key_for(d, 25, 1, 180, versions)
        )
        with self.assertRaises(ValueError):
            core.edit(
                d,
                "captions",
                rows=rows,
                style=[88, "white", 15, "reveal", "bubble", {"0-30": [-1]}],
            )

        def frame(n):
            return run(core.command(d, "-", 180, n, 1))

        self.assertNotEqual(frame(0), frame(24))
        self.assertEqual(frame(0), frame(3))

    def test_title_and_caption_pixels(self):
        for fps in (25, 120):
            d = core.edit([], "aspect", fps=fps)
            d = core.edit(
                d,
                "layer",
                kind="title",
                start=0,
                track=0,
                length=30,
                text="字幕 100%\n测试",
                entrance="rise",
                layout=dict(
                    text_render.DEFAULT,
                    accent="测试",
                    look="bubble",
                    spacing=7,
                    loop="float",
                ),
            )
            d = core.edit(
                d,
                "captions",
                rows=[[3, 26, r"测试 {\pos(0,0)} 123"]],
                style=[90, "white", 9, "karaoke", "neon"],
            )
            self.assertEqual(d, core.check(core.unpack(core.pack(d))))

            def pixels(start, n, d=d):
                return np.frombuffer(
                    run(core.command(d, "-", 270, start, n, loop_frames=True)), np.uint8
                ).reshape(n, 270, 480, 3)

            movie = pixels(0, 30)
            self.assertGreater(movie[10].max(), 220)
            for n in (0, 7, 18, 29):
                self.assertLess(
                    np.mean(np.abs(movie[n].astype(float) - pixels(n, 1)[0])), 0.2
                )
            with self.assertRaises(ValueError):
                core.edit(
                    d, "layer_style", layout=dict(text_render.DEFAULT, spacing=-1)
                )

    def test_export_and_reopen(self):
        d = core.edit(
            [dict(self.clip, length=45)],
            "audio_fx",
            values=[dict(audio_fx.settings({}), noise=8, pitch=3, balance=50)],
        )
        d = core.edit(
            d,
            "captions",
            rows=[[0, 35, "视频剪辑"]],
            style=[62, "white", 8, "highlight", "comic"],
        )
        d = core.edit(
            d,
            "layer",
            kind="title",
            track=1,
            start=0,
            length=45,
            text="演示\nDEMO",
            layout=dict(text_render.DEFAULT, loop="pulse"),
            exit="sink",
            outro=12,
        )
        path = self.root / "新建工程.lilier"
        core.save(path, d)
        reopened = core.check(core.unpack(json.loads(path.read_text())))
        self.assertEqual(d, reopened)
        video = self.root / "成片.mp4"
        run(core.export_args(reopened, video, height=720))
        info = json.loads(
            run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(video)])
        )
        video_stream, audio = info["streams"]
        self.assertEqual(int(video_stream["nb_frames"]), 45)
        self.assertAlmostEqual(float(audio["duration"]), 1.5, delta=0.025)
        self.assertEqual(audio["channels"], 2)

    def test_proof_and_translate(self):
        rows = [[3, 9, "李莉尔"], [10, 14, "其他"]]
        out = caption_tools.replace_rows(rows, "李", "里", "李莉尔=利莉尔")
        self.assertEqual(out[0], [3, 9, "利莉尔"])
        self.assertEqual(rows[0][2], "李莉尔")
        with self.assertRaises(ValueError):
            caption_tools.replace_rows(rows, "李莉尔", "", "")
        with self.assertRaises(ValueError):
            caption_tools.translated(rows, {"lines": ["a"]}, True)
        self.assertEqual(
            caption_tools.translated(rows, {"lines": ["A", "B"]}, True)[1],
            [10, 14, "其他\nB"],
        )
        self.assertEqual(
            speech_tools.bilingual(rows, [[3, 8, "A"], [10, 15, "B"]])[0][2],
            "李莉尔\nA",
        )
        _, data = ai_provider.request_data(
            "OpenAI",
            "local-test",
            "example-key",
            "译英",
            {"lines": ["文本"]},
            captions=True,
        )
        self.assertNotIn(b"example-key", data)
        self.assertIn("lines", json.loads(data)["messages"][0]["content"])

    def test_rail_navigation(self):
        w = self.window([self.clip])
        w.seek(24)
        page = audio_ui.open_audio(w)
        page.fields["pitch"].setValue(2)
        bar = w.rail.tabs
        QTest.qWait(80)
        self.assertIsNone(QApplication.activeModalWidget())
        self.assertFalse(page.isWindow())
        self.assertEqual(w.dockWidgetArea(w.rail.dock), Qt.RightDockWidgetArea)
        QTest.mousePress(bar, Qt.LeftButton, pos=QPoint(195, 12))
        QTest.mouseMove(bar, QPoint(90, 12))
        QTest.mouseRelease(bar, Qt.LeftButton, pos=QPoint(90, 12))
        self.assertEqual(bar.currentIndex(), 1)
        QTest.keyClick(bar, Qt.Key_Right)
        self.assertEqual(bar.currentIndex(), 2)
        event = QWheelEvent(
            QPoint(40, 12),
            bar.mapToGlobal(QPoint(40, 12)),
            QPoint(),
            QPoint(-120, 0),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.ScrollUpdate,
            False,
        )
        QApplication.sendEvent(bar, event)
        self.assertEqual(bar.currentIndex(), 3)
        self.assertEqual(w.f, 24)
        c = w.rail.current
        c.add.click()
        c.body.setPlainText("字幕草稿")
        QTest.keyClick(bar, Qt.Key_Home)
        self.assertIs(w.rail.current, page)
        self.assertEqual(page.fields["pitch"].value(), 2)
        page.applyBtn.click()
        self.assertEqual(w.d[0]["audio_fx"]["pitch"], 2)
        self.assertIs(open_captions(w), c)
        self.assertEqual(c.body.toPlainText(), "字幕草稿")
        c.applyBtn.click()
        self.assertEqual(len(w.undo), 2)
        self.assertEqual(w.d.captions[0][2], "字幕草稿")
        w.history(w.undo, w.redo)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, [self.clip])

    def test_rail_focus_cancel_and_lock(self):
        w = self.window([self.clip])
        rail = w.rail
        page = audio_ui.open_audio(w)
        page.fields["pitch"].setValue(3)
        w.line.lockTrack(0)
        self.assertIsNone(rail.current)
        self.assertFalse(w.undo)
        w.line.lockTrack(0)
        page = audio_ui.open_audio(w)
        self.assertEqual(page.fields["pitch"].value(), 0)
        rail.dock.setFloating(True)
        rail.dock.resize(282, 360)
        for name in rail.tools:
            tab = rail.open(name)
            QTest.qWait(50)
            self.assertEqual(tab.scroll.horizontalScrollBar().maximum(), 0, name)
            self.assertTrue(tab.applyBtn.isVisible())
        stems = audio_ui.open_audio(w, True)
        stems.browse()
        self.assertIsNone(QApplication.activeModalWidget())
        stems.child.path.setText(str(self.root))
        stems.child.applyBtn.click()
        self.assertEqual(stems.directory.text(), str(self.root))
        stems.model.browse()
        QTest.keyClick(stems.child.path, Qt.Key_Escape)
        self.assertIsNone(stems.child)
        QTest.keyClick(rail.tabs, Qt.Key_Escape)
        self.assertFalse(rail.dock.isVisible())
        self.assertFalse(w.undo)

    def test_rail_cancel_running_job(self):
        import time

        def worker(progress, check):
            for _ in range(30):
                check()
                time.sleep(0.01)
            return True

        w = self.window([self.clip])
        page = open_captions(w)
        speech_ui.run_task(page, "测试取消", worker, self.fail)
        w.rail.dock.close()
        wait(lambda: not w.rail.workers, 3000)
        self.assertFalse(w.undo)
        self.assertIsNone(w.rail.current)

    def test_audio_window(self):
        w = self.window([])
        self.assertFalse(w.processAction.isEnabled())
        doc = [self.clip, dict(self.clip, start=155, gain=50)]
        w.replace(doc, None, doc)
        w.line.locked.add(0)
        w.refresh()
        self.assertFalse(w.stemAction.isEnabled())
        w.line.locked.clear()
        w.multi = {0, 1}
        w.refresh()
        dlg = audio_ui.open_audio(w)
        dlg.sliders[0].setFocus()
        wait(lambda: dlg.sliders[0].hasFocus(), 2000)
        QTest.keyClick(dlg.sliders[0], Qt.Key_Up)
        self.assertEqual(dlg.fields[0].value(), 1)
        QTest.keyClick(dlg, Qt.Key_Escape)
        self.assertEqual(w.d, doc)
        dlg = audio_ui.open_audio(w)
        dlg.scan.click()
        wait(lambda: dlg.pending is None, 8000)
        self.assertTrue(dlg.applyBtn.isEnabled(), dlg.status.text())
        dlg.applyBtn.click()
        delta = w.d[1]["audio_fx"]["trim"] - w.d[0]["audio_fx"]["trim"]
        self.assertAlmostEqual(delta, 60, delta=2)
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, doc)

    def test_caption_window(self):
        d = core.edit([self.clip], "captions", rows=[[3, 50, "错误的名词"]])
        w = self.window(d)
        dlg = open_captions(w)
        dlg.motion.setCurrentIndex(2)
        dlg.look.setCurrentIndex(2)
        dlg.alignBtn.click()
        wait(lambda: dlg.task is None, 8000)
        self.assertIn("3-50", dlg.clock, dlg.status.text())
        dlg.proof.click()
        f = dlg.child
        f.find.setText("错误")
        f.replace.setText("正确")
        f.ok.click()
        dlg.translate.click()
        t = dlg.child
        with patch.object(t.provider, "send") as send:
            t.key.setText("example-key")
            t.request()
            self.assertIsNone(QApplication.activeModalWidget())
            self.assertIn("正确的名词", t.child.details.toPlainText())
            t.child.reject()
            send.assert_not_called()
            t.request()
            t.child.applyBtn.click()
            send.assert_called_once()
            t.receive({"lines": ["Correct term"]})
        self.assertFalse(t.key.text())
        wait(lambda: dlg.image.pixmap() and not dlg.image.pixmap().isNull(), 5000)
        dlg.applyBtn.click()
        self.assertEqual(canvas.style(w.d)[3:5], ["reveal", "bubble"])
        self.assertEqual(w.d.captions[0][2], "正确的名词\nCorrect term")
        w.history(w.undo, w.redo)
        self.assertEqual(w.d, d)

    def test_title_window(self):
        w = self.window([])
        w.titleLayer.trigger()
        panel = w.titlePanel
        QTest.keyClicks(panel.text, "Hello")
        QTest.keyClick(panel.text, Qt.Key_Return)
        QTest.keyClicks(panel.text, "Lilier")
        self.assertEqual(panel.text.text(), "Hello\nLilier")

        panel.choose.click()
        color = panel.layoutPage
        self.assertIsNone(QApplication.activeModalWidget())
        color.body.setText("#98C6E4")
        color.applyBtn.click()
        self.assertEqual(panel.color.text(), "#98C6E4")
        panel.pages["style"].layoutButton.click()
        dlg = panel.layoutPage
        self.assertIsInstance(dlg, LayoutPage)
        self.assertIsNone(QApplication.activeModalWidget())
        dlg.fields["accent"].setText("Lilier")
        dlg.fields["look"].setCurrentIndex(2)
        dlg.keep.click()
        self.assertFalse(w.d)
        panel.commit()
        self.assertEqual(w.d[0]["layout"]["accent"], "Lilier")
        w.history(w.undo, w.redo)
        self.assertFalse(w.d)

    def test_stem_insert(self):
        d = [self.clip]
        s = media(self.root / "test-stem.wav", np.zeros((240000, 2)))
        tracks = audio_fx.stem_tracks(d, 0, {1})
        self.assertEqual(tracks, [2, 3])
        paths = [s[0]["path"]] * 2
        out = core.edit(d, "stems", paths=paths, tracks=tracks)
        self.assertEqual(out[0]["gain"], 0)
        self.assertEqual(d[0]["gain"], 100)
        self.assertEqual([c["length"] for c in out], [150] * 3)
        with self.assertRaises(ValueError):
            audio_fx.stem_tracks(d, 0, {1, 2, 3})

    def test_cancel_task(self):
        def work(progress, check):
            import time

            for _ in range(200):
                time.sleep(0.005)
                check()

        w = self.window([])
        page = w.rail.open("画幅")
        speech_ui.run_task(page, "测试取消", work, self.fail)
        self.assertIsNone(QApplication.activeModalWidget())
        QTimer.singleShot(50, page.task.reject)
        wait(lambda: page.task is None, 3000)
        self.assertIn("取消", page.status.text())

    if os.getenv("LILIER_SYNTHETIC_SPEECH_TEST"):

        def test_real_models(self):
            root = Path(".lab/ui-review")
            d = [core.probe(root / "b12-voice.wav")]
            w = self.window(d)
            dlg = open_captions(w)
            dlg.recognize.click()
            step = dlg.child
            step.dual.setChecked(True)
            step.language.setCurrentIndex(1)
            step.model.path.setText(str(root / speech_tools.WHISPER))
            step.applyBtn.click()
            wait(lambda: step.task is None, 60000)
            self.assertTrue(dlg.rows, dlg.status.text())
            self.assertIn("\n", dlg.rows[0][2])
            dlg.reject()
            stems = audio_ui.open_audio(w, True)
            stems.model.path.setText(str(root / speech_tools.VOCAL))
            stems.directory.setText(str(self.root))
            stems.applyBtn.click()
            wait(lambda: stems.task is None, 90000)
            self.assertEqual(len(w.d), 3, w.statusBar().currentMessage())
            self.assertEqual(w.d[0]["gain"], 0)
            w.history(w.undo, w.redo)
            self.assertEqual(w.d, d)


if __name__ == "__main__":
    unittest.main()

"""Run the real Qt event loop against disposable synthetic sources."""

import tempfile, time, subprocess as sp
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, Qt, QPoint, QEventLoop
from PySide6.QtTest import QTest
from app import Editor
from core import probe

app = QApplication.instance() or QApplication([])


def wait_until(predicate, timeout=10):
    if predicate():
        return
    # Run Qt's normal dispatcher so background AV decoders can acquire the GIL.
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: loop.quit() if predicate() else None)
    timer.start(10)
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(round(timeout * 1000))
    loop.exec()
    if not predicate():
        raise AssertionError(
            (
                w.statusBar().currentMessage(),
                w.f,
                w.jobs,
                getattr(w.preview, "last", None),
            )
        )


with tempfile.TemporaryDirectory() as root:
    from launch_ui import start

    cover = start()
    assert cover.isVisible() and not cover.grab().isNull()
    cover.stage("正在创建工作区…")
    cover.hide()
    print("Native splash OK")
    src = Path(root) / "样片.mp4"
    sp.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=30:d=7",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=520:duration=7",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(src),
        ],
        check=True,
    )
    w = Editor(root)
    w.show()
    try:
        w.add(str(src))
        w.apply("split", frame=90)
        w.apply("set", track=1, start=70, scale=65, fx=["反色"])
        w.seek(13)
        frames = []
        w.preview.frame.connect(lambda f, img: frames.append((f, time.perf_counter())))
        w.play()
        wait_until(lambda: not w.playing, 18)
        print(
            "play",
            len(frames),
            frames[:2],
            frames[-2:],
            w.statusBar().currentMessage(),
            flush=True,
        )
        assert frames[0][0] == 13 and frames[-1][0] == 189 and len(frames) > 90
        assert 4.8 < frames[-1][1] - frames[0][1] < 8
        assert w.waves and len(w.preview.ready) == 4
        # Composited frames must be immediately reusable without decoding.
        last_key = w.preview.frame_key(189)
        assert last_key in w.ram and w.ram.used <= w.ram.limit
        w.seek(189)
        assert not w.timer.isActive() and w.view.img == w.ram[last_key]
        w.ram.clear()
        w.seek(81)
        wait_until(lambda: w.currentKey in w.ram)
        w.seek(80)
        wait_until(lambda: w.currentKey in w.ram)
        assert w.preview.frame_key(76) in w.ram
        assert w.preview.frame_key(75) not in w.ram
        original_key = w.currentKey
        image = w.ram[original_key]
        request = w.seek_id
        w.seek(78)
        assert not w.timer.isActive()
        w.receive_window(request, original_key, {20: w.view.img})
        assert w.ram[original_key] == image
        w.seek(80)
        k0 = w.preview.segment(0)[0]
        k1 = w.preview.segment(70)[0]
        w.apply("set", opacity=60)
        assert w.preview.segment(0)[0] == k0 and w.preview.segment(70)[0] != k1
        assert w.currentKey not in w.ram
        w.history(w.undo, w.redo)
        assert w.preview.segment(70)[0] == k1
        assert w.currentKey == original_key and w.view.img == image
        w.res.setCurrentIndex(0)
        assert w.currentKey not in w.ram
        w.res.setCurrentIndex(1)
        assert w.currentKey == original_key and not w.timer.isActive()
        w.line.snap = False
        pt = w.line.bounds(w.d[1]).topLeft() + QPoint(2, 18)
        QTest.mousePress(w.line, Qt.LeftButton, pos=pt)
        QTest.mouseMove(w.line, pt + QPoint(20, 0))
        QTest.mouseRelease(w.line, Qt.LeftButton, pos=pt + QPoint(20, 0))
        assert w.d[1]["start"] == 80 and w.d[1]["src"] == 100, w.d
        wait_until(lambda: w.backup.exists())
        w.snapshot()
        w2 = Editor(Path(root) / "second")
        w2.read(w.backup, True)
        assert w2.d == w.d and w2.changed()
        w2.saved = w2.d
        w2.close()
        out = Path(root) / "out.mp4"
        w.render(out)
        wait_until(lambda: "export" not in w.jobs, 35)
        assert out.exists() and probe(out)["total"] == 190
        # Exercise the v0.3 paths in the packaged application as well.
        assert w.apply("add_track")
        assert w.apply("set", track=5)
        assert w.apply("speed", value=125)
        assert w.apply("key", frame=80, channel="scale", value=60)
        assert w.apply("key", frame=98, channel="scale", value=90)
        assert w.apply("interval", frame=80, channel="scale", mode=[20, 85, 15, 75])
        assert w.detach()
        assert w.d[-1]["kind"] == "audio"
        w.seek(91)
        wait_until(lambda: w.currentKey in w.ram)
        assert w.view.img and w.fields["scale"].value() > 60
        w.choose_channel("scale")
        w.select_all_keys()
        assert w.keySet == {80, 98}
        w.shift_keys(2)
        assert w.keySet == {82, 100}
        w.history(w.undo, w.redo)
        assert w.keySet == {80, 98}
        w.selectAllClips()
        assert w.apply("set", start=85)
        w.history(w.undo, w.redo)
        assert w.d[1]["start"] == 80
        w.multi.clear()
        w.refresh()
        assert w.apply("key", frame=80, channel="angle", value=12)
        w.linkKeys.trigger()
        w.select_all_keys()
        assert w.linkKeys.isChecked() and 80 in w.keySet
        w.shift_keys(1)
        assert 81 in w.keySet and w.fields["angle"].value() == 12
        w.history(w.undo, w.redo)
        assert w.linkKeys.isChecked() and 80 in w.keySet
        assert w.apply("key", frame=80, channel="hue", value=0)
        assert w.apply("key", frame=100, channel="hue", value=110)
        w.seek(90)
        wait_until(lambda: w.currentKey in w.ram)
        assert w.fields["hue"].value() == 55 and w.resetColor.isEnabled()
        w.visuals.reveal()
        w.visuals.search.setText("柔焦")
        QTest.keyClick(w.visuals.search, Qt.Key_Return)
        assert not w.effectPanel.dock.isHidden()
        blur = w.fxParams["ffmpeg.gblur.sigma"]
        assert blur.field.value() == 5 and blur.isEnabled()
        blur.field.setValue(12)
        assert w.d[w.i]["fx"][-1]["params"]["sigma"] == 12
        w.history(w.undo, w.redo)
        assert blur.field.value() == 5
        w.history(w.undo, w.redo)
        assert all(row.spec.id != "ffmpeg.gblur" for row in w.effectPanel.rows)
        w.copy_attributes()
        assert w.pasteAttrs.isEnabled()
        w.selectAllClips()
        assert w.apply("group")
        w.multi.clear()
        w.refresh()
        assert w.selection() == set(range(len(w.d))) and w.ungroupBtn.isEnabled()
        assert w.apply("ungroup")
        w.history(w.undo, w.redo)
        assert all(c.get("group") == 1 for c in w.d)
        lengths = [c["length"] for c in w.d]
        assert w.trimGroupBtn.isEnabled() and w.apply(
            "trim", left_delta=1, right_delta=-1
        )
        assert [c["length"] for c in w.d] == [n - 2 for n in lengths]
        w.history(w.undo, w.redo)
        assert [c["length"] for c in w.d] == lengths
        base = probe(src)
        lane = [dict(base, start=j * 40, length=40, src=20) for j in range(4)]
        w.replace(lane, None, lane)
        w.cutMode.setCurrentIndex(w.cutMode.findData("roll"))
        assert w.apply("roll", side="right", delta=5)
        assert [c["start"] for c in w.d] == [0, 45, 80, 120]
        assert w.apply("ripple_trim", side="right", delta=-5)
        assert [c["start"] for c in w.d] == [0, 40, 75, 115]
        w.cutMode.setCurrentIndex(w.cutMode.findData("magnetic"))
        assert w.apply("magnetic_move", track=0, frame=95)
        assert [c["start"] for c in w.d] == [75, 0, 35, 115]
        w.multi = {0, 1}
        w.refresh()
        w.delete_selection()
        assert [c["start"] for c in w.d] == [0, 40]
        w.history(w.undo, w.redo)
        assert w.selection() == {0, 1} and len(w.d) == 4
        print("Timeline modes OK")
        w.selectAllClips()
        assert w.apply("nest")
        assert w.d[0]["kind"] == "compound"
        w.adjustLayer.trigger()
        assert w.d[-1]["kind"] == "adjustment"
        assert w.apply("effect_add", type_id="ffmpeg.negate")
        assert w.apply("track_audio", track=0, mode="mute")
        assert w.apply("anchor", x=50, y=0)
        assert w.d[-1]["pivot"] == [50, 0]
        print("Layers and track audio OK")
        w.replace([], None, [])
        assert w.apply("aspect", fps=25) and w.add(str(src))
        assert w.d.fps == 25
        assert w.apply("captions", rows=[[0, 10, "上"]], lane=1)
        assert w.apply("captions", rows=[[0, 10, "下"]])
        assert w.apply(
            "matte",
            value=dict(
                type="path",
                points=[[100, 100], [900, 100], [500, 950]],
                feather=4,
                invert=False,
            ),
        )
        assert w.apply("ramp", points=[[0, 100, 100, 100], [1000, 180, 180, 180]])
        assert w.d[0]["ramp"]["points"][1][1] == 180
        import core

        assert sp.check_output(
            core.command(w.d, "-", 180, 0, 1), **core.hidden()
        ).startswith(b"\x89PNG")
        print("25 fps, two captions, polygon and Bezier OK")
        w.replace([], None, [])
        assert w.apply(
            "layer",
            kind="title",
            track=0,
            start=0,
            length=24,
            text="Lilier",
            style="ice",
            entrance="rise",
            intro=10,
        )
        assert w.apply("look", value=dict(id="teal", strength=65))
        assert w.apply(
            "layer", kind="sound", track=1, start=0, length=24, sound="chime", pitch=-2
        )
        assert sp.check_output(
            core.command(w.d, "-", 180, 8, 1), **core.hidden()
        ).startswith(b"\x89PNG")
        pcm = sp.check_output(
            core.command(w.d, "-", 180, 0, 24, audition=True), **core.hidden()
        )
        assert len(pcm) == 24 * 48000 // core.canvas.rate(w.d) * 4 and any(pcm)
        print("Animated title, look and synthesized sound OK")
        from concurrent.futures import ThreadPoolExecutor
        from live_client import request

        assert not w.bridge.code and w.bridge.start()
        with ThreadPoolExecutor(1) as pool:
            query = pool.submit(request, w.bridge.code, "inspect")
            wait_until(query.done)
            info = query.result()
            assert info["clips"][0]["style"] == "ice"
            trial = pool.submit(
                request,
                w.bridge.code,
                "run",
                revision=info["revision"],
                steps=[dict(op="set", i=0, scale=76)],
                dry_run=True,
            )
            wait_until(trial.done)
            assert trial.result()["changed"] and w.d[0]["scale"] == 100
        w.bridge.stop()
        assert not w.bridge.code
        test_stack = [dict(enabled=False, sha256="0" * 64, params=[])] * 2
        extended = core.edit(w.d, "frei0r", 0, value=test_stack)
        assert core.format_version(extended) == 14 and not core.frei0r_host.filters(
            extended[0]
        )
        print("Live Agent pipe, draft isolation and offline plugin stack OK")
        from plugin_ui import PluginCheck

        plugins = Path(root) / "synthetic"
        folder = (
            plugins / "PlugIns" / "Effects" / "Set" / "Contents" / "Win64" / "Nested"
        )
        folder.mkdir(parents=True)
        (folder / "candidate.prm").write_bytes(b"synthetic, not a plugin")
        dlg = PluginCheck(w)
        dlg.open()
        dlg.paths.addItem(str(plugins))
        dlg.paths.setCurrentRow(0)
        assert dlg.run.isEnabled()
        dlg.run.click()
        wait_until(lambda: dlg.process is None)
        assert dlg.table.topLevelItemCount() == 1, dlg.status.text()
        assert dlg.table.topLevelItem(0).text(0) == "candidate.prm"
        dlg.selftest.click()
        wait_until(lambda: dlg.host.process is None)
        assert "4/4" in dlg.status.text(), dlg.status.text()
        dlg.reject()
        print("Recursive plugin search and 4/4 host frames OK")
        # Exercise late imports and the native bridge in the packaged process.
        import effects
        import onnxruntime as ort
        from studio_workspace import Studio

        assert Studio and "CPUExecutionProvider" in ort.get_available_providers()
        print("ONNX Runtime", ort.__version__, ort.get_available_providers())
        look = next(s.id for s in effects.STUDIO if s.id.startswith("look."))
        scene = core.edit([probe(src)], "effect_add", type_id=look)
        scene = core.edit(scene, "effect_add", type_id="studio.glow")
        scene = core.edit(scene, "masks", value=[dict(type="ellipse", feather=12)])
        scene = core.edit(scene, "layer", kind="null", track=1, start=0, length=4)
        scene = core.edit(scene, "bind", 0, target=1)
        export = Path(root) / "合成自检.mp4"
        sp.run(core.export_args(scene, export, 720, count=4), check=True, **core.hidden())
        assert probe(export)["length"] == 4
        print("Studio LUT, glow, mask, null binding and 720p export OK")
        from launch_ui import VERSION

        print("GUI smoke OK ·", VERSION)
    finally:
        w.saved = w.d
        w.close()

"""Frame-accurate handoff files. No plug-in binary or cached path is executed."""

import json
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree as ET

import canvas
import core
import transitions

AE = "After Effects"
PR = "Premiere Pro"


def installed(host):
    import winreg

    exe = {AE: "AfterFX.exe", PR: "Adobe Premiere Pro.exe"}[host]
    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths" + "\\" + exe
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as app:
            path = Path(winreg.QueryValueEx(app, "")[0].strip('"'))
            if (
                path.is_absolute()
                and path.name.lower() == exe.lower()
                and path.is_file()
            ):
                return path
    except OSError:
        pass


def selection(doc, ids):
    clips = sorted((doc[i] for i in ids), key=lambda c: c["start"])
    if not 1 <= len(clips) <= 24 or any(
        c["kind"] not in ("video", "image") or "group" in c for c in clips
    ):
        raise ValueError("请选择 1–24 段未编组的同轨视频或图片")
    for a, b in pairwise(clips):
        if a["track"] != b["track"] or a["start"] + a["length"] != b["start"]:
            raise ValueError("请选择同轨相接的画面片段")
    return clips


def render_args(doc, clip, path):
    # Bake this clip alone, without other layers, subtitles, sound or transitions.
    single = core.Project([transitions.plain(clip)], core.track_count(doc))
    single.aspect, single.fps = canvas.aspect(doc), canvas.rate(doc)
    single.fill = getattr(doc, "fill", False)
    single.mute = [clip["track"]]
    return core.export_args(
        single, path, quality=16, start=clip["start"], count=clip["length"]
    )


def return_track(doc, clips, locked):
    start = clips[0]["start"]
    end = clips[-1]["start"] + clips[-1]["length"]
    for track in range(clips[0]["track"] + 1, core.track_count(doc)):
        if track not in locked and not any(
            c["track"] == track
            and c["start"] < end
            and c["start"] + c["length"] > start
            for c in doc
        ):
            return track
    raise ValueError("请先在原片段上方添加或解锁一条空轨")


def premiere_xml(files, lengths, fps, size):
    """Final Cut Pro 7 XML with independent source files at each cut."""

    def value(parent, key, data):
        ET.SubElement(parent, key).text = str(data)

    def rate(obj):
        node = ET.SubElement(obj, "rate")
        value(node, "timebase", fps)
        value(node, "ntsc", "FALSE")

    def format_info(obj):
        node = ET.SubElement(obj, "samplecharacteristics")
        rate(node)
        value(node, "width", size[0])
        value(node, "height", size[1])
        value(node, "pixelaspectratio", "square")
        value(node, "fielddominance", "none")

    tree = ET.Element("xmeml", version="5")
    sequence = ET.SubElement(tree, "sequence", id="sequence-1")
    value(sequence, "name", files[0].parent.name)
    value(sequence, "duration", sum(lengths))
    rate(sequence)
    video = ET.SubElement(ET.SubElement(sequence, "media"), "video")
    format_info(ET.SubElement(video, "format"))
    track = ET.SubElement(video, "track")
    at = 0
    for i, (path, frames) in enumerate(zip(files, lengths, strict=True), 1):
        item = ET.SubElement(track, "clipitem", id=f"clipitem-{i}")
        value(item, "name", path.name)
        value(item, "duration", frames)
        rate(item)
        value(item, "start", at)
        at += frames
        value(item, "end", at)
        value(item, "in", 0)
        value(item, "out", frames)
        source = ET.SubElement(item, "file", id=f"file-{i}")
        value(source, "name", path.name)
        value(source, "pathurl", path.as_uri().replace("file:///", "file://localhost/"))
        rate(source)
        value(source, "duration", frames)
        format_info(ET.SubElement(ET.SubElement(source, "media"), "video"))
    return ET.tostring(tree, encoding="utf-8", xml_declaration=True)


def ae_script(files, lengths, fps, size):
    data = {
        "files": [p.name for p in files],
        "frames": lengths,
        "fps": fps,
        "width": size[0],
        "height": size[1],
        "total": sum(lengths),
    }
    return AE_SCRIPT.replace("__JOB__", json.dumps(data))


# ExtendScript runs only in AE, with an explicit user action. Use the effect list
# registered by the host, never a guessed match name from an AEX filename.
AE_SCRIPT = r"""
(function (job) {
    var folder = new File($.fileName).parent;
    var effects = app.effects, matches = [];
    var dialog = new Window("dialog", "Lilier Cut - After Effects");
    dialog.alignChildren = "fill";
    dialog.add("statictext", undefined, "搜索 AE 已注册的效果，应用到所选片段");
    var query = dialog.add("edittext", undefined, "");
    var list = dialog.add("listbox", undefined, []);
    list.preferredSize = [460, 270];
    var row = dialog.add("group");
    row.add("button", undefined, "取消", {name:"cancel"});
    var plain = row.add("button", undefined, "只创建合成");
    var apply = row.add("button", undefined, "添加效果", {name:"ok"});
    plain.onClick = function () { dialog.close(3); };
    list.onChange = function () { apply.enabled = list.selection !== null; };
    function find() {
        list.removeAll();
        matches = [];
        var term = query.text.toLowerCase();
        for (var i = 0; i < effects.length; i++) {
            var fx = effects[i];
            var title = fx.category + "  /  " + fx.displayName + "   [" + fx.matchName + "]";
            if (fx.category && title.toLowerCase().indexOf(term) >= 0) {
                matches.push(fx.matchName);
                list.add("item", title);
            }
        }
        apply.enabled = false;
    }
    query.onChanging = find;
    find();
    query.active = true;
    var answer = dialog.show();
    if (answer !== 1 && answer !== 3) return;
    var match = answer === 1 && list.selection ? matches[list.selection.index] : null;
    app.beginUndoGroup("Lilier Cut");
    try {
        var comp = app.project.items.addComp("Lilier Cut", job.width, job.height, 1,
                                             job.total / job.fps, job.fps);
        var at = 0;
        for (var j = 0; j < job.files.length; j++) {
            var file = new File(folder.fsName + "/" + job.files[j]);
            var footage = app.project.importFile(new ImportOptions(file));
            var layer = comp.layers.add(footage);
            layer.startTime = at / job.fps;
            layer.inPoint = at / job.fps;
            at += job.frames[j];
            layer.outPoint = at / job.fps;
            if (match) {
                var group = layer.property("ADBE Effect Parade");
                if (!group.canAddProperty(match)) throw Error(match);
                group.addProperty(match);
            }
        }
        comp.openInViewer();
        comp.layer(job.files.length).selected = true;
    } catch (e) {
        alert("创建合成或添加效果失败，可在 AE 中撤销此次操作。\n" + e.toString());
    } finally {
        app.endUndoGroup();
    }
})(__JOB__);
"""

"""One-shot local Agent interface. Stdout is always one JSON response."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import core
from agent_api import Session


from live_client import request, unique_fields


def read_plan(args):
    if not args.plan:
        raise ValueError("run 需要 --plan 文件或 - 读取标准输入")
    if args.plan == "-":
        payload = sys.stdin.buffer.read(262145)
    else:
        with open(args.plan, "rb") as stream:
            payload = stream.read(262145)
    if len(payload) > 262144:
        raise ValueError("计划超过 256 KiB")
    plan = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    if not isinstance(plan, dict) or plan.keys() != {"steps"}:
        raise ValueError("计划只接受 steps 数组")
    return plan


def run(args):
    if args.live is not None:
        if args.live == "env":
            args.live = os.environ.get("LILIER_CONNECTION", "")
        if (
            args.project
            or args.asset
            or args.pack
            or args.out
            or args.render
            or args.preview is not None
        ):
            raise ValueError("实时窗口不接受文件、导入或输出参数")
        if args.action in ("inspect", "catalog"):
            if args.apply or args.plan or args.revision is not None:
                raise ValueError("查询不接受编辑参数")
            return request(args.live, args.action)
        if args.revision is None:
            raise ValueError("请先 inspect 并传 --revision")
        if args.action == "undo":
            if args.plan or not args.apply:
                raise ValueError("实时撤销需要 --apply 且不接受计划")
            return request(args.live, "undo", revision=args.revision)
        return request(
            args.live,
            "run",
            revision=args.revision,
            steps=read_plan(args)["steps"],
            dry_run=not args.apply,
        )
    if args.apply or args.revision is not None or args.action == "undo":
        raise ValueError("该操作仅用于 --live 实时窗口")
    root = Path(args.out).resolve() if args.out else None
    if root and root.exists():
        raise FileExistsError("输出目录已存在，请使用新目录")
    if (args.render or args.preview is not None) and not root:
        raise ValueError("生成文件需要 --out 新目录")
    if args.action != "run" and (root or args.plan):
        raise ValueError("仅 run 可以执行计划或输出文件")
    with tempfile.TemporaryDirectory() as temp:
        path = args.project
        if not path:
            path = Path(temp) / "project.lilier"
            core.save(path, [])
        session = Session(
            path,
            allow_edit=args.action == "run",
            preview=args.preview is not None,
            imports=args.asset,
            packs=args.pack,
        )
        if args.action == "catalog":
            return session.catalog()
        if args.action == "inspect":
            return session.inspect()
        plan = read_plan(args)
        result = session.transaction(0, plan["steps"], dry_run=root is None)
        if not root:
            return result
        root.parent.mkdir(parents=True, exist_ok=True)
        files = ["project.lilier"]
        with tempfile.TemporaryDirectory(dir=root.parent) as stage:
            stage = Path(stage)
            core.save(stage / files[0], session.doc)
            if args.preview is not None:
                (stage / "preview.png").write_bytes(
                    session.frame(session.revision, args.preview)
                )
                files.append("preview.png")
            if args.render:
                dest = stage / "video.mp4"
                cmd = core.export_args(session.doc, dest, height=args.height)
                subprocess.run(
                    core.graph_args(cmd, stage / "render.ffgraph"),
                    check=True,
                    capture_output=True,
                )
                probe = core.probe(dest, core.canvas.rate(session.doc))
                if probe["total"] != core.duration(session.doc):
                    raise ValueError("导出帧数不一致")
                files.append("video.mp4")
            session.verify(session.revision)
            root.mkdir()
            published = []
            try:
                for name in files:
                    os.link(stage / name, root / name)
                    published.append(name)
            except OSError:
                for name in published:
                    if (root / name).samefile(stage / name):
                        (root / name).unlink()
                if not any(root.iterdir()):
                    root.rmdir()
                raise
        return dict(result, files=files, state=session.inspect())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("inspect", "catalog", "run", "undo"))
    p.add_argument(
        "--project",
        help="Existing .lilier file (read only). Defaults to an empty project.",
    )
    p.add_argument("--live", help="Connection code from Edit > Agent")
    p.add_argument("--revision", type=int)
    p.add_argument(
        "--apply", action="store_true", help="Show live approval in the editor"
    )
    p.add_argument("--asset", action="append", default=[])
    p.add_argument("--pack", action="append", default=[])
    p.add_argument("--plan", help="UTF-8 JSON steps file. Use - for stdin.")
    p.add_argument("--out", help="New output directory. Omit for a dry run.")
    p.add_argument("--preview", type=int)
    p.add_argument("--render", action="store_true")
    p.add_argument("--height", type=int, choices=(720, 1080, 2160), default=1080)
    args = p.parse_args()
    try:
        data = run(args)
    except (
        OSError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        RecursionError,
        subprocess.SubprocessError,
    ) as exc:
        msg = (
            "媒体处理失败，请检查 FFmpeg、输入素材与工程设置"
            if isinstance(exc, subprocess.SubprocessError)
            else str(exc)
        )
        print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "result": data}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

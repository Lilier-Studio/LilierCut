"""Opt-in stdio server for a single locally selected project."""

import argparse
from typing import Any
import tempfile
from pathlib import Path

from mcp.server.fastmcp import FastMCP, Image

from agent_api import Session, registry


def confirm(dest, revision, frames):
    import ctypes

    message = f"版本 {revision}，共 {frames} 帧。允许创建以下新文件吗？\n{dest}"
    return (
        ctypes.windll.user32.MessageBoxW(None, message, "Lilier Cut · 确认输出", 0x124)
        == 6
    )


def server(session):
    mcp = FastMCP("Lilier Cut")

    @mcp.tool()
    def inspect_project() -> dict[str, Any]:
        """Query revision and zero-based clips, tracks and allowed import IDs. No file paths."""
        return session.inspect()

    @mcp.tool()
    def list_effects() -> list[dict[str, Any]]:
        """List registered effect IDs and parameter ranges."""
        return registry()

    @mcp.tool()
    def creative_catalog() -> dict[str, Any]:
        """List effects, sounds, looks and edit examples. See title_presets for authoring and importing style, entrance and exit packs."""
        return session.catalog()

    @mcp.tool()
    def edit_transaction(
        revision: int, steps: list[dict], dry_run: bool = True
    ) -> dict[str, Any]:
        """Validate or apply an atomic batch in memory. Example steps [{"op":"split","i":0,"frame":30}]. For add use asset ID, never a path."""
        return session.transaction(revision, steps, dry_run)

    @mcp.tool()
    def history(revision: int, redo: bool = False) -> int:
        """Undo or redo a complete transaction. Returns the new revision."""
        return session.history(revision, redo)

    @mcp.tool()
    def preview_frame(revision: int, frame: int) -> Image:
        """Return one project PNG only when the owner explicitly enabled previews."""
        return Image(data=session.frame(revision, frame), format="png")

    @mcp.tool()
    def request_output(revision: int, kind: str) -> dict[str, Any]:
        """Request a new lilier copy or mp4 render. Requires local interactive owner approval."""
        return session.output(revision, kind)

    return mcp


def live_server(code, editable):
    from live_client import request, endpoint

    endpoint(code)
    mcp = FastMCP("Lilier Cut · 当前窗口")

    def query(action):
        result = request(code, action)
        if not editable:
            result["operations"] = []
            result["undo"] = 0
        return result

    @mcp.tool()
    def inspect_project() -> dict[str, Any]:
        """Read live revision, playhead, selected zero-based clip IDs and locked tracks. No media paths or text."""
        return query("inspect")

    @mcp.tool()
    def creative_catalog() -> dict[str, Any]:
        """Inspect live actions and templates. See title_presets for authoring style, entrance and exit packs for desktop import."""
        return query("catalog")

    if editable:

        @mcp.tool()
        def edit_transaction(
            revision: int, steps: list[dict], dry_run: bool = True
        ) -> dict[str, Any]:
            """Validate against this window. With dry_run=false await local review. Do not retry after ambiguous failures."""
            return request(code, "run", revision=revision, steps=steps, dry_run=dry_run)

        @mcp.tool()
        def undo_last_agent_edit(revision: int) -> dict[str, Any]:
            """Ask the owner to undo only the latest Agent transaction. Reject if a manual edit intervened."""
            return request(code, "undo", revision=revision)

    return mcp


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("project", nargs="?")
    p.add_argument(
        "--live",
        action="store_true",
        help="Use LILIER_CONNECTION for a live editor session",
    )
    p.add_argument("--edit", action="store_true")
    p.add_argument("--pack", action="append", default=[])
    p.add_argument("--preview", action="store_true")
    p.add_argument("--asset", action="append", default=[])
    p.add_argument("--output-dir", type=Path)
    args = p.parse_args()
    if args.live:
        import os

        code = os.environ.pop("LILIER_CONNECTION", "")
        if (
            not code
            or args.project
            or args.asset
            or args.preview
            or args.output_dir
            or args.pack
        ):
            p.error("--live requires LILIER_CONNECTION and only accepts --edit")
        live_server(code, args.edit).run(transport="stdio")
        raise SystemExit
    if not args.project:
        p.error("project or --live is required")
    with tempfile.NamedTemporaryFile(
        prefix="lilier-session-", suffix=".jsonl", delete=False
    ) as log:
        logfile = Path(log.name)
    import sys

    print("Lilier Cut session log", logfile, file=sys.stderr)
    session = Session(
        args.project,
        allow_edit=args.edit,
        preview=args.preview,
        imports=args.asset,
        packs=args.pack,
        outdir=args.output_dir,
        confirm=confirm,
        log=logfile,
    )
    server(session).run(transport="stdio")

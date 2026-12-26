"""Real local SDK and stdio round trips using only synthetic files."""

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import core
from agent_api import Session
from otio_exchange import export_timeline, import_timeline


class Interop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "工程.lilier"
        self.src = self.root / "色卡 001.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=160x90:r=30:d=1",
                "-c:v",
                "libx264",
                str(self.src),
            ],
            check=True,
        )
        self.doc = core.edit([], "add", path=str(self.src), start=3, src=5, length=20)
        core.save(self.path, self.doc)

    def test_transaction_conflict_and_permissions(self):
        session = Session(self.path)
        self.assertNotIn(str(self.src), str(session.inspect()))
        with self.assertRaises(PermissionError):
            session.transaction(0, [{"op": "delete"}], False)
        with self.assertRaises(PermissionError):
            session.frame(0, 6)
        session = Session(
            self.path,
            allow_edit=True,
            imports=[self.src],
            preview=True,
            log=self.root / "audit.jsonl",
        )
        ops = [{"op": "split", "frame": 10}, {"op": "nest", "indices": [0, 1]}]
        self.assertEqual(session.transaction(0, ops)["revision"], 0)
        with self.assertRaises(ValueError):
            session.transaction(0, ops + [{"op": "trim", "left": 90}], False)
        self.assertEqual(session.doc, self.doc)
        with self.assertRaises(ValueError):
            session.transaction(0, [{"op": "add", "path": str(self.src)}], False)
        self.assertEqual(session.transaction(0, ops, False)["revision"], 1)
        self.assertTrue(session.frame(1, 6))
        with self.assertRaises(ValueError):
            session.history(0)
        self.assertEqual(session.history(1), 2)
        self.assertEqual(session.doc, self.doc)
        self.assertEqual(session.history(2, True), 3)
        session.transaction(3, [{"op": "add", "asset": 0, "track": 1}], False)
        self.assertEqual(len(session.doc), 2)
        self.path.write_text("[]")
        with self.assertRaises(ValueError):
            session.history(4)
        self.assertNotIn("mp4", (self.root / "audit.jsonl").read_text())

    def test_confirm_new_output_only(self):
        session = Session(self.path, outdir=self.root, confirm=lambda *_: False)
        with self.assertRaises(PermissionError):
            session.output(0, "lilier")
        session.confirm = lambda *_: True
        session.output(0, "lilier")
        self.assertEqual(
            json.loads((self.root / "工程-r0.lilier").read_text()), core.pack(self.doc)
        )
        with self.assertRaises(FileExistsError):
            session.output(0, "lilier")
        session.output(0, "mp4")
        self.assertEqual(core.probe(self.root / "工程-r0.mp4")["total"], 23)

    def test_otio(self):
        d = core.edit(self.doc, "split", frame=10)
        d = core.edit(d, "set", 1, start=17, track=2)
        text, losses = export_timeline(d)
        self.assertEqual(losses, [])
        with self.assertRaises(ValueError):
            import_timeline(text, [])
        result, warnings = import_timeline(text, [self.src])
        self.assertEqual(result, d)
        self.assertTrue(warnings)
        text, losses = export_timeline(core.edit(d, "set", 1, opacity=50))
        self.assertIn("opacity", losses[0])
        text, losses = export_timeline(core.edit(d, "nest", indices=[0, 1]))
        self.assertIn("空隙", losses[0])

    def test_new_rates(self):
        for fps in (24, 25, 48, 50, 60, 120):
            doc = core.edit(
                core.edit([], "aspect", fps=fps), "add", path=self.src, start=5
            )
            text, losses = export_timeline(doc)
            self.assertFalse(losses)
            decoded, _ = import_timeline(text, [self.src])
            self.assertEqual(decoded, doc)
            self.assertEqual(decoded.fps, fps)

    def test_mcp_stdio(self):
        async def run():
            params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-X",
                    "utf8",
                    str(Path(__file__).with_name("lilier_mcp.py")),
                    str(self.path),
                    "--edit",
                    "--preview",
                ],
            )
            async with (
                stdio_client(params) as (read, write),
                ClientSession(read, write) as client,
            ):
                await client.initialize()
                self.assertEqual({t.name for t in (await client.list_tools()).tools},{"inspect_project","list_effects","edit_transaction","history","preview_frame","request_output","creative_catalog"})
                catalog=await client.call_tool("creative_catalog",{})
                self.assertIn("teal",catalog.structuredContent["look"])
                self.assertIn("example_pack", catalog.structuredContent["title_presets"])
                trial=await client.call_tool("edit_transaction",dict(revision=0,steps=catalog.structuredContent["examples"]))
                self.assertEqual(trial.structuredContent["clips"],3)
                self.assertTrue(trial.structuredContent["dry_run"])
                state = await client.call_tool("inspect_project", {})
                self.assertEqual(state.structuredContent["duration"], 23)
                op = await client.call_tool(
                    "edit_transaction",
                    dict(
                        revision=0, steps=[{"op": "split", "frame": 9}], dry_run=False
                    ),
                )
                self.assertEqual(op.structuredContent["clips"], 2)
                preview = await client.call_tool(
                    "preview_frame", dict(revision=1, frame=9)
                )
                self.assertEqual(preview.content[0].mimeType, "image/png")
                denied = await client.call_tool(
                    "request_output", dict(revision=1, kind="mp4")
                )
                self.assertTrue(denied.isError)
                result = await client.call_tool("history", dict(revision=1))
                self.assertFalse(result.isError)
                self.assertFalse((await client.call_tool("list_effects", {})).isError)

        asyncio.run(asyncio.wait_for(run(), timeout=45))


if __name__ == "__main__":
    unittest.main()

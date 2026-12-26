"""Exercise both MCP live permissions against the synthetic window in test_live."""

import asyncio
import os
from pathlib import Path
import sys
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    for edit in (False, True):
        args = ["-X", "utf8", str(Path(__file__).with_name("lilier_mcp.py")), "--live"]
        if edit:
            args.append("--edit")
        params = StdioServerParameters(
            command=sys.executable,
            args=args,
            env={"LILIER_CONNECTION": os.environ["LILIER_CONNECTION"]},
        )
        async with (
            stdio_client(params) as (read, write),
            ClientSession(read, write) as client,
        ):
            await client.initialize()
            names = {tool.name for tool in (await client.list_tools()).tools}
            expect = {"inspect_project", "creative_catalog"}
            if edit:
                expect.update({"edit_transaction", "undo_last_agent_edit"})
            assert names == expect
            state = (await client.call_tool("inspect_project", {})).structuredContent
            assert state["clips"][0]["scale"] == 96
            assert state["live"] and bool(state["operations"]) == edit
            catalog = (await client.call_tool("creative_catalog", {})).structuredContent
            assert "look" in catalog
            if not edit:
                continue
            args = dict(
                steps=[dict(op="set", i=0, scale=87)], revision=state["revision"]
            )
            trial = await client.call_tool("edit_transaction", args)
            assert trial.structuredContent["changed"]
            result = await client.call_tool(
                "edit_transaction", dict(args, dry_run=False)
            )
            assert not result.isError
            current = (await client.call_tool("inspect_project", {})).structuredContent
            assert current["clips"][0]["scale"] == 87
            result = await client.call_tool(
                "undo_last_agent_edit", dict(revision=current["revision"])
            )
            assert not result.isError
            assert (await client.call_tool("inspect_project", {})).structuredContent[
                "clips"
            ][0]["scale"] == 96


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), timeout=35))

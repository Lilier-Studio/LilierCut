"""Standalone self-test process. No imports from user-configured plugin directories."""

import runpy
import sys
from pathlib import Path
from typing import ClassVar


class Crossfade:
    """Self-owned CPU transition: packed, premultiplied RGBA8 in and out."""

    descriptor: ClassVar[dict] = {
        "id": "lilier.test.crossfade",
        "version": 1,
        "name": "双输入叠化",
        "inputs": 2,
        "format": "RGBA8 premultiplied",
        "parameters": [
            {"key": "reverse", "label": "反向", "type": "bool", "default": False}
        ],
    }

    @staticmethod
    def process(a, b, frame, length, reverse):
        if reverse:
            a, b = b, a
        last = length - 1
        if frame == 0:
            return a
        if frame == last:
            return b
        return bytes(
            (x * (last - frame) + y * frame + last // 2) // last
            for x, y in zip(a, b, strict=True)
        )


if __name__ == "__main__":
    try:
        # -I excludes the script directory. Resolve just the fixed sibling protocol.
        protocol = runpy.run_path(
            str(Path(__file__).resolve().with_name("host_protocol.py"))
        )
        protocol["serve"](sys.stdin.buffer, sys.stdout.buffer, Crossfade)
    except (OSError, ValueError, RecursionError):
        sys.exit(2)

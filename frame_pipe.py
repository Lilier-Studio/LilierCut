"""Private per-process frei0r bridge. Only project-owned code handles RGBA.
Jobs are immutable, addressed by digest, and removed with the session directory.
"""

import hashlib
import json
from multiprocessing.connection import Listener
from pathlib import Path
import secrets
import shutil
import struct
import sys
import threading
import traceback

import frei0r_host

_lock = threading.Lock()
_session = None


def _serve(conn, root):
    try:
        with conn:
            token = conn.recv_bytes(64)
            if len(token) != 64 or token.strip(b"0123456789abcdef"):
                return
            payload = (root / token.decode()).read_bytes()
            if hashlib.sha256(payload).hexdigest().encode() != token:
                return
            config = json.loads(payload)
            w, h = struct.unpack("<II", conn.recv_bytes(8))
            if not 0 < w * h <= 160_000_000:
                return
            import numpy as np
            import frame_ops

            while True:
                (timestamp,) = struct.unpack("<d", conn.recv_bytes(8))
                data = conn.recv_bytes(w * h * 4)
                image = np.frombuffer(data, np.uint8).reshape(h, w, 4)
                result = frame_ops.process(
                    image, config, round(timestamp * config["fps"])
                )
                conn.send_bytes(np.ascontiguousarray(result).data.cast("B"))
    except (BrokenPipeError, EOFError, ConnectionResetError):
        pass
    except Exception:
        traceback.print_exc()


def _listen(listener, root):
    while True:
        try:
            conn = listener.accept()
        except OSError:
            return
        threading.Thread(target=_serve, args=(conn, root), daemon=True).start()


def node(**config):
    global _session
    payload = json.dumps(config, separators=(",", ":"), allow_nan=False).encode()
    digest = hashlib.sha256(payload).hexdigest()
    with _lock:
        root = frei0r_host.directory()
        if _session is None:
            folder = (
                Path(sys._MEIPASS)
                if getattr(sys, "frozen", False)
                else Path(__file__).parent / "build/native"
            )
            dll = folder / "lilier_frames.dll"
            if not dll.is_file():
                raise ValueError("缺少帧处理器，请运行 ./lilier.ps1 native 后重试")
            shutil.copyfile(dll, root / dll.name)
            sid = secrets.token_hex(16)
            listener = Listener(r"\\.\pipe\lilier-" + sid, family="AF_PIPE")
            threading.Thread(target=_listen, args=(listener, root), daemon=True).start()
            _session = sid
        target = root / digest
        if not target.exists():
            target.write_bytes(payload)
    return (
        "format=rgba,frei0r=filter_name=lilier_frames:filter_params="
        + _session
        + digest
    )

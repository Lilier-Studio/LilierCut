"""Binary QProcess pipes for PyInstaller --windowed and normal Python."""

import os
import sys


def stream(name, std, mode):
    file = getattr(sys, name)
    if file is not None:
        return file.buffer
    # A windowed bootloader can leave Python streams unset even when the
    # parent passed valid Windows pipe handles in STARTUPINFO.
    import ctypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.argtypes = [ctypes.c_ulong]
    kernel.GetStdHandle.restype = ctypes.c_void_p
    handle = kernel.GetStdHandle(std)
    if not handle or handle == ctypes.c_void_p(-1).value:
        raise OSError("missing pipe")
    flags = os.O_BINARY | (os.O_RDONLY if mode == "rb" else os.O_WRONLY)
    return os.fdopen(msvcrt.open_osfhandle(handle, flags), mode)


def run(task):
    source = stream("stdin", -10, "rb")
    sink = stream("stdout", -11, "wb")
    if task == "--plugin-probe":
        import plugin_probe

        plugin_probe.run(source, sink, stream("stderr", -12, "wb"))
    elif task == "--frame-worker":
        from crossfade_worker import Crossfade
        from host_protocol import serve

        serve(source, sink, Crossfade)
    else:
        raise ValueError("unknown worker")

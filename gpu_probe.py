"""Optional Windows GPU probe, run out of process before starting the editor."""

import ctypes
import json
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path

from launch_source import ENV, ROOT, fetch

INFO = json.loads((ROOT / "legal/wheels-origin.json").read_bytes())[
    "onnxruntime-directml"
]
TARGET = ENV / ("directml-" + INFO["sha256"][:16])
# Tiny synthetic ONNX Add(float[4], float[4]) -> float[4], opset 13.
MODEL = bytes.fromhex(
    "08083a4f0a100a01610a016212036f7574220341646412064c696c696572"
    "5a0f0a0161120a0a08080112040a0208045a0f0a0162120a0a08080112040a020804"
    "62110a036f7574120a0a08080112040a0208044202100d"
)


def report(message):
    print(message, flush=True)


def supported():
    # D3D12CreateDevice with a null output pointer tests support without keeping a device.
    iid = uuid.UUID("189819f1-1db6-4b57-be54-1821339b85f7").bytes_le
    try:
        return (
            ctypes.WinDLL("d3d12.dll", winmode=0x800).D3D12CreateDevice(
                None, 0xB000, iid, None
            )
            >= 0
        )
    except (OSError, AttributeError):
        return False


def probe(folder):
    sys.path.insert(0, str(folder))
    import numpy as np
    import onnxruntime as ort

    if not Path(ort.__file__).resolve().is_relative_to(folder.resolve()):
        raise RuntimeError("未加载独立的 DirectML 组件")
    options = ort.SessionOptions()
    options.enable_mem_pattern = False
    options.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
    session = ort.InferenceSession(
        MODEL, sess_options=options, providers=["DmlExecutionProvider"]
    )
    session.disable_fallback()
    if session.get_providers()[0] != "DmlExecutionProvider":
        raise RuntimeError("DirectML 不可用")
    x = np.arange(4, dtype=np.float32)
    result = session.run(None, {"a": x, "b": x})[0]
    if not np.array_equal(result, x + x):
        raise RuntimeError("推理结果未通过校验")


def run(allow_download):
    report("正在检测 DirectX 12 设备…")
    if not supported():
        report("未检测到兼容的 DirectX 12 设备。可更新显卡驱动或使用 CPU。")
        return 1
    if not TARGET.exists():
        if not allow_download:
            report("未找到已启用的组件。可重新启用 GPU，或使用 CPU。")
            return 1
        report("正在从 PyPI 下载 DirectML 组件…")
        with tempfile.TemporaryDirectory(dir=ENV) as tmp:
            wheel = Path(tmp) / "gpu.whl"
            fetch(
                INFO,
                wheel,
                lambda n: report(
                    f"正在下载 DirectML 组件  {n / 1048576:.1f} / 24.0 MB"
                ),
            )
            report("已核对 SHA-256，正在解压…")
            stage = Path(tmp) / "component"
            with zipfile.ZipFile(wheel) as package:
                package.extractall(stage)
            stage.rename(TARGET)
    report("正在验证 DirectML 推理…")
    probe(TARGET)
    report("显卡已通过 DirectML 推理测试。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run(sys.argv[1:] == ["--enable"]))
    except Exception as exc:  # noqa: BLE001 - Native provider errors cross a process boundary.
        report(
            f"检测或下载失败（{type(exc).__name__}）。请检查网络和显卡驱动，或使用 CPU。"
        )
        raise SystemExit(1)

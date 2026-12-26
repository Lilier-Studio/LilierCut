"""Local Windows named-pipe client. No network or project file access."""

import json
import re
import os

LIMIT = 300000


def endpoint(code):
    if not isinstance(code, str) or not re.fullmatch("[a-f0-9]{32}", code):
        raise ValueError("连接码应为窗口提供的 32 位小写十六进制字符串")
    return "LilierCut-" + code


def unique_fields(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("计划中存在重复字段")
        result[k] = v
    return result


def request(code, action, **kwargs):
    packet = (
        json.dumps(
            dict(action=action, **kwargs), ensure_ascii=False, allow_nan=False
        ).encode()
        + b"\n"
    )
    if len(packet) > LIMIT:
        raise ValueError("请求过长")
    if os.name != "nt":
        raise ValueError("当前仅支持 Windows 本机桌面")
    name = endpoint(code)
    try:
        with open("\\\\.\\pipe\\" + name, "r+b", buffering=0) as pipe:
            while packet:
                n = pipe.write(packet)
                if not n:
                    raise OSError()
                packet = packet[n:]
            raw = bytearray()
            while not raw.endswith(b"\n"):
                part = pipe.read(65536)
                if not part or len(raw) + len(part) > 8388608:
                    raise OSError()
                raw.extend(part)
    except OSError:
        raise ValueError("无法连接窗口，请确认已开启本机连接且连接码仍有效") from None
    data = json.loads(raw)
    if not data["ok"]:
        raise ValueError(data["error"])
    return data["result"]

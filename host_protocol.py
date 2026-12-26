"""Lilier frame protocol v1. Only bounded control messages and packed RGBA bytes."""

import json
import struct

VERSION = 1
MAX_HEADER = 2048
MAX_PIXELS = 1920 * 1080
PLUGIN = "lilier.test.crossfade"


def packet(header, pixels=b""):
    data = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode()
    if not 0 < len(data) <= MAX_HEADER:
        raise ValueError("invalid header")
    return struct.pack(">I", len(data)) + data + pixels


def validate(header):
    if (
        not isinstance(header, dict)
        or type(header.get("v")) is not int
        or header["v"] != VERSION
    ):
        raise ValueError("version")
    if type(header.get("seq")) is not int or not 0 <= header["seq"] < 2**31:
        raise ValueError("sequence")
    common = {"v", "seq", "op"}
    if header.get("op") == "describe" and header.keys() == common:
        return 0
    if (
        header.keys()
        != common | {"id", "w", "h", "stride", "frame", "length", "reverse"}
        or header["op"] != "render"
        or header["id"] != PLUGIN
    ):
        raise ValueError("unsupported request")
    if any(type(header[k]) is not int for k in ("w", "h", "stride", "frame", "length")):
        raise ValueError("integer fields required")
    w, h = header["w"], header["h"]
    if not (
        1 <= w <= 4096
        and 1 <= h <= 4096
        and w * h <= MAX_PIXELS
        and header["stride"] == w * 4
    ):
        raise ValueError("bad dimensions")
    if (
        type(header["reverse"]) is not bool
        or not 0 <= header["frame"] < header["length"] <= 120
        or header["length"] < 3
    ):
        raise ValueError("bad time or parameters")
    return w * h * 4


def read_exact(stream, count):
    block = stream.read(count)
    if len(block) != count:
        raise ValueError("truncated request")
    return block


def serve(source, sink, implementation):
    previous = -1
    while prefix := source.read(4):
        if len(prefix) != 4:
            raise ValueError("short prefix")
        length = struct.unpack(">I", prefix)[0]
        if not 0 < length <= MAX_HEADER:
            raise ValueError("header too large")
        header = json.loads(read_exact(source, length))
        size = validate(header)
        if header["seq"] <= previous or (previous == -1) != (size == 0):
            raise ValueError("stale sequence")
        previous = header["seq"]
        reply = {"v": VERSION, "seq": previous, "bytes": size}
        if not size:
            reply["descriptor"] = implementation.descriptor
            pixels = b""
        else:
            a = read_exact(source, size)
            b = read_exact(source, size)
            pixels = implementation.process(
                a, b, header["frame"], header["length"], header["reverse"]
            )
            if not isinstance(pixels, bytes) or len(pixels) != size:
                raise ValueError("bad output")
        sink.write(packet(reply, pixels))
        sink.flush()

"""Read-only candidate inventory worker. Never import, map or execute a candidate."""

import hashlib
import json
import os
import struct
import sys
from pathlib import Path

NATIVE = {
    ".prm": "Premiere 候选",
    ".aex": "AE 候选",
    ".ofx": "OpenFX 候选",
    ".dll": "通用 DLL",
}
OTHER = {
    ".ccx": "UXP 安装包",
    ".zxp": "扩展安装包",
    ".prfpset": "Premiere 预设",
    ".mogrt": "动态图形模板",
}
IGNORE = {".venv", ".lab", "build", "dist", ".git", "node_modules", "__pycache__"}
MAX_SIZE = 256 * 1024 * 1024
MAX_FILES = 8192
MAX_ENTRIES = 250000


def continuum_directory():
    """Locate the latest version in the local Continuum AE installation."""
    base = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles")
    if not base:
        return None
    root = Path(base) / "BorisFX" / "ContinuumAE"
    try:
        versions = [p for p in root.iterdir() if p.name.isdecimal() and p.is_dir()]
        for version in sorted(versions, key=lambda p: int(p.name), reverse=True):
            folder = version / "plugins64" / "Continuum Plug-ins"
            if folder.is_dir() and not any(
                linked(p) for p in (folder, *folder.parents)
            ):
                return folder
    except OSError:
        pass
    return None


def inspect_pe(file, size):
    """Bounded PE header and resource-type lookup, not a loader or ABI validator."""

    def read(at, n):
        if at < 0 or n < 0 or n > 4096 or at + n > size:
            raise ValueError
        file.seek(at)
        block = file.read(n)
        if len(block) != n:
            raise ValueError
        return block

    def number(at, fmt="<I"):
        return struct.unpack(fmt, read(at, struct.calcsize(fmt)))[0]

    if read(0, 2) != b"MZ":
        raise ValueError
    pe = number(60)
    if pe < 64 or read(pe, 4) != b"PE\0\0":
        raise ValueError
    machine, sections, _, _, _, optional, flags = struct.unpack(
        "<HHIIIHH", read(pe + 4, 20)
    )
    if not flags & 0x2000 or not 1 <= sections <= 96:
        raise ValueError
    arch = {0x8664: "x64", 0x14C: "x86", 0xAA64: "ARM64"}.get(machine, "未知")
    header = pe + 24
    magic = number(header, "<H")
    if (
        magic not in (0x10B, 0x20B)
        or (arch == "x86" and magic != 0x10B)
        or (arch in ("x64", "ARM64") and magic != 0x20B)
    ):
        raise ValueError
    base = 112 if magic == 0x20B else 96
    if optional < base:
        raise ValueError
    section_table = read(header + optional, sections * 40)
    if optional < base + 24 or number(header + base - 4) < 3:
        return arch, False
    rva, length = struct.unpack("<II", read(header + base + 16, 8))
    if not rva or not length:
        return arch, False
    for i in range(sections):
        address, raw_length, raw = struct.unpack_from(
            "<III", section_table, i * 40 + 12
        )
        delta = rva - address
        if not 0 <= delta < raw_length:
            continue
        root = raw + delta
        available = min(length, raw_length - delta, size - root)
        if available < 16:
            raise ValueError
        named = number(root + 12, "<H")
        if named > 256 or 16 + named * 8 > available:
            raise ValueError
        for k in range(named):
            name = number(root + 16 + k * 8)
            offset = name & 0x7FFFFFFF
            if not name & 0x80000000 or offset + 2 > available:
                raise ValueError
            if (
                number(root + offset, "<H") == 4
                and offset + 10 <= available
                and read(root + offset + 2, 8).lower() == b"p\x00i\x00p\x00l\x00"
            ):
                return arch, True
        return arch, False
    raise ValueError


def candidate(path):
    ext = path.suffix.lower()
    row = {
        "path": str(path),
        "family": NATIVE.get(ext, OTHER.get(ext)),
        "arch": "—",
        "hash": "",
        "pipl": False,
        "status": "非原生模块 · 未解包",
    }
    if ext not in NATIVE:
        return row
    try:
        with path.open("rb") as file:
            before = os.fstat(file.fileno())
            if before.st_size > MAX_SIZE:
                row["status"] = "过大，跳过（>256 MiB）"
                return row
            arch, marker = inspect_pe(file, before.st_size)
            file.seek(0)
            sha = hashlib.sha256()
            left = before.st_size
            while left:
                chunk = file.read(min(left, 1024 * 1024))
                if not chunk:
                    raise ValueError
                sha.update(chunk)
                left -= len(chunk)
            after = os.fstat(file.fileno())
            if (before.st_size, before.st_mtime_ns) != (
                after.st_size,
                after.st_mtime_ns,
            ):
                raise ValueError
            row.update(
                arch=arch,
                pipl=marker,
                hash=sha.hexdigest(),
                status=(
                    "非 x64 · 不加载"
                    if arch != "x64"
                    else "需 Premiere 验证"
                    if ext == ".prm"
                    else "未试算 · 兼容性未知"
                    if ext == ".aex"
                    else "未验证 · 无运行宿主"
                ),
            )
    except (ValueError, struct.error):
        row["status"] = "PE 头异常或非 Windows DLL"
    except OSError:
        row["status"] = "无法读取"
    return row


def linked(path):
    return path.is_symlink() or path.is_junction()


def inventory(roots, notify=None):
    if not isinstance(roots, list) or not 1 <= len(roots) <= 16:
        raise ValueError("请选择 1–16 个插件目录")
    result = dict(
        items=[], warnings=[], limited=False, directories=0, entries=0, omitted=0
    )
    todo = []
    seen = set()
    found = set()

    def warn(msg):
        if len(result["warnings"]) < 32:
            result["warnings"].append(msg)

    for root in roots:
        path = Path(root)
        if (
            not path.is_absolute()
            or path == path.parent
            or str(path).startswith("\\\\")
            or any(part.lower() in IGNORE or part == ".." for part in path.parts)
            or any(linked(p) for p in (path, *path.parents))
            or not path.is_dir()
        ):
            warn(f"跳过离线、受限或非本机目录：{path}")
        else:
            todo.append(path)
    # Enumerate before hashing so unrelated runtime DLLs never crowd out plugins.
    while todo:
        directory = todo.pop()
        if directory in seen:
            continue
        seen.add(directory)
        try:
            with os.scandir(directory) as entries:
                result["directories"] += 1
                for entry in entries:
                    if result["entries"] >= MAX_ENTRIES:
                        result["limited"] = True
                        warn("达到目录项上限，请选择较小的子目录")
                        todo.clear()
                        break
                    result["entries"] += 1
                    if entry.is_symlink() or entry.is_junction():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() not in IGNORE:
                            todo.append(Path(entry.path))
                        else:
                            result["omitted"] += 1
                    elif entry.is_file(follow_symlinks=False):
                        ext = os.path.splitext(entry.name)[1].lower()
                        if ext in NATIVE or ext in OTHER:
                            found.add(Path(entry.path))
        except OSError:
            warn(f"无法访问：{directory}")

    def order(path):
        ext = path.suffix.lower()
        return (
            0 if ext in (".prm", ".aex", ".ofx") else 2 if ext == ".dll" else 1,
            ext,
            str(path).casefold(),
        )

    if len(found) > MAX_FILES:
        result["limited"] = True
        warn(f"共找到 {len(found)} 个候选，仅检查前 {MAX_FILES} 个")
    paths = sorted(found, key=order)[:MAX_FILES]
    if notify and len(paths) > 32:
        notify({"paths": list(map(str, paths)), "directories": result["directories"]})
    for i, path in enumerate(paths):
        result["items"].append(candidate(path))
        if notify and i % 50 == 49:
            notify({"done": i + 1, "total": len(paths)})
    return result


def run(source, sink, progress=None):
    roots = json.loads(source.read(65537))

    def send(data):
        progress.write(json.dumps(data, ensure_ascii=True).encode("ascii") + b"\n")
        progress.flush()

    sink.write(
        json.dumps(
            inventory(roots, send if progress else None), ensure_ascii=True
        ).encode("ascii")
    )
    sink.flush()


if __name__ == "__main__":
    run(sys.stdin.buffer, sys.stdout.buffer, sys.stderr.buffer)

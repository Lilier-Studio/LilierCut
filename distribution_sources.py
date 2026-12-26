"""Prepare local source archives only. No publication or execution of downloads."""

import argparse
import concurrent.futures
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from portable_build import ROOT, VERSION, sha256

CACHE = ROOT / ".lab/distribution/upstream"
DIST = ROOT / "dist"
LEGAL = ROOT / "legal"
PREFIX = f"LilierCut-{VERSION}"
DOCUMENTS = (
    "LICENSE",
    "BRAND.md",
    "THIRD_PARTY_NOTICES.md",
    "THIRD_PARTY_FEEDBACK.md",
    "DISTRIBUTION.md",
)


def verify(entry, fetch=False):
    name = entry["name"]
    if Path(name).name != name or not name.endswith(
        (".tar.xz", ".tar.gz", ".tar.bz2", ".tar.zst")
    ):
        raise ValueError(name)
    path = CACHE / name
    if path.exists():
        if sha256(path) != entry["sha256"]:
            raise ValueError(f"Unexpected SHA-256: {name}")
        return path
    if not fetch:
        raise FileNotFoundError(path)
    CACHE.mkdir(parents=True, exist_ok=True)
    errors = []
    for url in [entry["url"], *entry.get("mirrors", [])]:
        if not url.startswith("https://"):
            raise ValueError(url)
        with tempfile.TemporaryDirectory(dir=CACHE) as temp:
            download = Path(temp) / name
            try:
                with (
                    urllib.request.urlopen(url, timeout=90) as response,
                    download.open("wb") as out,
                ):
                    shutil.copyfileobj(response, out)
                if sha256(download) == entry["sha256"]:
                    download.replace(path)
                    return path
                errors.append(f"SHA-256 mismatch: {url}")
            except OSError as error:
                errors.append(str(error))
    raise RuntimeError(f"{name}: {errors}")


def project_files():
    # Only the two separately licensed assets below belong in the source ZIP.
    portrait = "assets/launch/portrait.jpg"
    paths = set(DOCUMENTS) | {
        "启动利莉尔.cmd",
        "AI 加速设置.cmd",
        "SOURCE_RUN.md",
        "install_vc.cmd",
        "lilier.ps1",
        "assets/credits/lilier.svg",
        portrait,
        ".gitignore",
        ".gitattributes",
        ".github/workflows/windows.yml",
        "repos.txt",
        "README.md",
        "DESIGN.md",
        "ARCHITECTURE.md",
        "AI_EDIT.md",
        "INTEROP.md",
        "PLUGIN_SPEC.md",
        "LICENSE_AUDIT.md",
        "CHANGELOG.md",
    }
    for pattern in (
        "*.py",
        "requirements*.txt",
        "native/*.cpp",
        "native/*.h",
        "legal/*.json",
        "legal/*.txt",
        "legal/COPYING.*",
        "legal/*.csv",
        ".agents/skills/lilier-cut/SKILL.md",
        ".agents/skills/lilier-cut/agents/*.yaml",
        ".agents/skills/lilier-cut/references/*",
    ):
        paths.update(
            p.relative_to(ROOT).as_posix() for p in ROOT.glob(pattern) if p.is_file()
        )
    for name in sorted(paths):
        path = ROOT / name
        if path.is_symlink() or path.resolve() != path or name.endswith(".env"):
            raise ValueError(name)
        if name.startswith(".agents/") and path.suffix not in {
            ".md",
            ".json",
            ".lilierpack",
            ".yaml",
        }:
            raise ValueError(name)
        if name == portrait:
            with path.open("rb") as image:
                if image.read(3) != b"\xff\xd8\xff":
                    raise ValueError(f"Invalid launch JPEG: {name}")
        else:
            path.read_text(encoding="utf-8-sig")
        yield path, name


def write_zip(label, entries):
    DIST.mkdir(exist_ok=True)
    final = DIST / f"{PREFIX}-{label}.zip"
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        file = Path(tmp) / final.name
        with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, name in entries:
                mode = zipfile.ZIP_STORED if ".tar." in name else zipfile.ZIP_DEFLATED
                if name.endswith(".cmd"):
                    script = path.read_text("utf-8-sig").replace("\n", "\r\n")
                    archive.writestr(PREFIX + "/" + name, script.encode("utf-8"))
                else:
                    archive.write(path, PREFIX + "/" + name, compress_type=mode)
        with zipfile.ZipFile(file) as archive:
            bad = archive.testzip()
            if bad:
                raise ValueError(bad)
        file.replace(final)
    print(final.name, sha256(final), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="download missing pinned sources"
    )
    parser.add_argument("--project-only", action="store_true")
    args = parser.parse_args()
    write_zip("Source", project_files())
    if args.project_only:
        return
    lock = json.loads((LEGAL / "sources.json").read_text("utf-8"))
    with concurrent.futures.ThreadPoolExecutor(4) as workers:
        paths = list(workers.map(lambda item: verify(item, args.fetch), lock))
    if len(set(paths)) != len(paths):
        raise ValueError("Duplicate source")
    entries = [
        (p, name)
        for p, name in project_files()
        if name in DOCUMENTS or name.startswith("legal/")
    ]
    entries.extend((p, "upstream/" + p.name) for p in paths)
    write_zip("ThirdParty-Sources-PARTIAL", entries)
    print(f"{len(paths)} archives verified. See DISTRIBUTION.md for unresolved items.")


if __name__ == "__main__":
    main()

"""Frame-accurate transcript decisions. Times are half-open, relative to the selected clip."""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import core


@dataclass(frozen=True)
class Cue:
    start: int
    end: int
    text: str


MAX_BYTES = 1024 * 1024
STAMP = re.compile(r"(\d{1,4}):([0-5]\d):([0-5]\d)[,.](\d{3})")


def milliseconds(value):
    match = STAMP.fullmatch(value.strip())
    if not match:
        raise ValueError("时间戳应为 HH:MM:SS,mmm")
    h, m, s, ms = map(int, match.groups())
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def parse(data, clip, source=False, fps=30):
    if len(data) > MAX_BYTES:
        raise ValueError("字幕超过 1 MiB，请先分段")
    try:
        content = (
            data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
        )
    except UnicodeDecodeError:
        raise ValueError("请将字幕另存为 UTF-8 编码") from None
    if not content or "\x00" in content:
        raise ValueError("没有可用的 SRT 对白")
    origin = core.source_tick(clip) if source else 0
    speed = clip.get("speed", 100) if source else 100

    def relative(ms):
        # Map a timestamp to the nearest edit boundary without converting to seconds.
        return (ms * fps - origin * 10 + speed * 5) // (speed * 10)

    cues = []
    previous = 0
    for number, block in enumerate(re.split(r"\n(?:[ \t]*\n)+", content), 1):
        lines = block.strip().splitlines()
        if lines and lines[0].strip().isdigit():
            lines = lines[1:]
        if len(lines) < 2 or lines[0].count("-->") != 1:
            raise ValueError(f"第 {number} 条缺少时间范围或正文")
        a, b = map(milliseconds, lines[0].split("-->"))
        if a < previous or a >= b:
            raise ValueError(f"第 {number} 条时间倒置或重叠，请校对字幕")
        previous = b
        left = max(0, relative(a))
        end = min(clip["length"], relative(b))
        if left >= end:
            continue
        body = "\n".join(line.strip() for line in lines[1:]).strip()
        if not body or len(body) > 1000 or "-->" in body:
            raise ValueError(f"请检查第 {number} 条正文或空行")
        cues.append(Cue(left, end, body))
        if len(cues) > 1500:
            raise ValueError("所选片段内超过 1500 句，请分段处理")
    if not cues:
        raise ValueError("没有与片段相交的对白，请检查字幕时间基准")
    return cues


def read_srt(path, clip, source, fps=30):
    path = Path(path)
    if path.suffix.lower() != ".srt" or not path.is_file():
        raise ValueError("请选择 SRT 字幕文件")
    with path.open("rb") as f:
        return parse(f.read(MAX_BYTES + 1), clip, source, fps)


def whisper_command(clip, model, fps=30):
    if not clip["audio"] or clip.get("speed", 100) != 100 or clip.get("phase", 0):
        raise ValueError("本地转写需要原速且带声音的片段")
    if clip["length"] > 1800 * fps:
        raise ValueError("单次转写最多 30 分钟，请先分割")
    path = Path(model).resolve(strict=True)
    if (
        not path.is_file()
        or path.suffix.lower() != ".bin"
        or any(ch in str(path) for ch in "'\r\n")
    ):
        raise ValueError("请选择路径不含单引号的本地 whisper.cpp .bin 模型")
    name = path.as_posix().replace(":", r"\:")
    graph = f"asetpts=PTS-STARTPTS,whisper=model='{name}':language=auto:use_gpu=0:queue=10:destination=-:format=srt"
    return [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-ss",
        str(clip["src"] / fps),
        "-t",
        str(clip["length"] / fps),
        "-i",
        clip["path"],
        "-map",
        "0:a:0",
        "-vn",
        "-af",
        graph,
        "-f",
        "null",
        "-",
    ]


def duplicates(cues):
    """Only adjacent, substantial, exact repeats. Keep the last take."""
    previous = ""
    result = set()
    for i, cue in enumerate(cues):
        words = unicodedata.normalize("NFKC", cue.text).casefold()
        key = "".join(x for x in words if x.isalnum())
        if (
            i
            and len(key) >= 4
            and key == previous
            and cue.start - cues[i - 1].end <= 60
        ):
            result.add(i - 1)
        previous = key
    return result


def decisions(answer, count):
    if not isinstance(answer, dict) or answer.keys() != {"omit"}:
        raise ValueError("AI 只能返回要剪去的句子编号")
    items = answer["omit"]
    if (
        not isinstance(items, list)
        or len(items) >= count
        or any(type(n) is not int or not 1 <= n <= count for n in items)
        or len(set(items)) != len(items)
    ):
        raise ValueError("AI 返回了重复、越界编号或要求删除全部，原选择未变")
    return {n - 1 for n in items}


def ranges(cues, omitted, length, compact=False, pad=3):
    """By default remove only unchecked speech. Tight mode also trims uncaptioned time."""
    if not cues or not set(range(len(cues))) - omitted:
        raise ValueError("请至少保留一句对白")
    pieces = []
    if compact:
        for i, cue in enumerate(cues):
            if i in omitted:
                continue
            left = max(cue.start - pad, cues[i - 1].end if i else 0)
            end = min(cue.end + pad, cues[i + 1].start if i + 1 < len(cues) else length)
            if pieces and left <= pieces[-1][1]:
                pieces[-1][1] = end
            else:
                pieces.append([left, end])
    else:
        left = 0
        for i, cue in enumerate(cues):
            if i in omitted:
                if left < cue.start:
                    pieces.append([left, cue.start])
                left = cue.end
        if left < length:
            pieces.append([left, length])
    if len(pieces) > 80:
        raise ValueError("保留区间超过 80 段，请分段处理")
    return pieces


def remap(cues, pieces, start):
    result = []
    index = 0
    for left, end in pieces:
        while index < len(cues) and cues[index].start < end:
            cue = cues[index]
            if left <= cue.start and cue.end <= end:
                result.append(
                    Cue(start + cue.start - left, start + cue.end - left, cue.text)
                )
            index += 1
        start += end - left
    return result


def stamp(frame, fps=30):
    seconds, ms = divmod((frame * 1000 + fps // 2) // fps, 1000)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02},{ms:03}"


def write_srt(path, cues, fps=30):
    path = Path(path)
    if path.suffix.lower() != ".srt" or not cues:
        raise ValueError("请指定新的 .srt 文件并保留至少一句")
    out = "".join(
        f"{i}\n{stamp(c.start, fps)} --> {stamp(c.end, fps)}\n{c.text}\n\n"
        for i, c in enumerate(cues, 1)
    )
    with path.open("x", encoding="utf-8-sig") as f:
        f.write(out)

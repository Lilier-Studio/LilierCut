import tempfile, shutil, os, time, ctypes as C, json, subprocess as sp
from pathlib import Path
from xml.etree import ElementTree as ET

temp = tempfile.TemporaryDirectory()
base = Path(".lab/official/Shotcut").resolve()


def graph(h, f, k, fx):
    root = ET.Element("mlt")
    shutil.copyfile(f".lab/{h}-{f}.mp4", Path(temp.name) / f"{h}-{f}.mp4")
    for i in range(k):
        pl = ET.SubElement(root, "playlist", id=f"p{i}")
        c = ET.SubElement(
            pl,
            "producer",
            resource=f"{h}-{f}.mp4",
            **{"in": "0", "out": str(4 * f - 1), "mlt_service": "avformat"},
        )
        if fx and not i:
            for name, params in [
                ("brightness", {"level": "1.15"}),
                ("avfilter.gblur", {"av.sigma": "5"}),
                ("avfilter.negate", {}),
            ]:
                ET.SubElement(c, "filter", mlt_service=name, **params)
    t = ET.SubElement(root, "tractor", id="main", out=str(4 * f - 1))
    for i in range(k):
        ET.SubElement(t, "track", producer=f"p{i}")
    for i in range(1, k):
        for service, params in [
            (
                "affine",
                {
                    "rect": f"{i * 5}% {i * 5}% {100 - i * 10}% {100 - i * 10}% 0.8",
                    "rotate_z": "10",
                },
            ),
            ("mix", {"always_active": "1", "sum": "1"}),
        ]:
            ET.SubElement(
                t,
                "transition",
                mlt_service=service,
                a_track="0",
                b_track=str(i),
                **params,
            )
    path = Path(temp.name) / "check.mlt"
    ET.ElementTree(root).write(path, encoding="utf-8")
    return str(path)


def load():
    global dll, handle
    os.environ["PATH"] = str(base) + os.pathsep + os.environ["PATH"]
    os.environ["MLT_DATA"] = str(base / "share/mlt")
    os.environ["MLT_PROFILES_PATH"] = str(base / "share/mlt/profiles")
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    C.windll.kernel32.SetDllDirectoryW(str(base))
    dll = C.CDLL(str(base / "libmlt-7.dll"))
    cwd = os.getcwd()
    os.chdir(base)
    call("factory_init", "probe")
    os.chdir(cwd)


def call(name, *args, r=C.c_void_p):
    fn = getattr(dll, "mlt_" + name)
    fn.restype = r
    fn.argtypes = [C.c_char_p if isinstance(a, str) else C.c_void_p for a in args]
    return fn(*[a.encode() if isinstance(a, str) else a for a in args])


def measure(h, f, k, fx):
    file = graph(h, f, k, fx)
    name = f"atsc_1080p_{f}" if h == 1080 else "uhd_2160p_30"
    profile = Path(temp.name) / "preview"
    text = (base / "share/mlt/profiles" / name).read_text()
    if os.getenv("LOW"):
        text = text.replace(f"width={h * 16 // 9}", "width=960").replace(
            f"height={h}", "height=540"
        )
    profile.write_text(text)
    prof = call("profile_init", str(profile))
    assert prof
    src = call("factory_producer", prof, "xml", file)
    con = call("factory_consumer", prof, "sdl2_audio", None)
    assert src and con
    props = call("consumer_properties", con)
    for key, val in [("real_time", 1), ("terminate_on_pause", 1), ("buffer", 12)]:
        call("properties_set_int", props, key, val, r=C.c_int)
    call("consumer_connect", con, call("producer_service", src), r=C.c_int)
    start = time.perf_counter()
    call("consumer_start", con, r=C.c_int)
    while (
        not call("consumer_is_stopped", con, r=C.c_int)
        and call("consumer_position", con, r=C.c_int) < 4 * f - 1
        and time.perf_counter() - start < 12
    ):
        time.sleep(0.02)
    elapsed = time.perf_counter() - start
    pos = call("consumer_position", con, r=C.c_int)
    drops = call("properties_get_int", props, "drop_count", r=C.c_int)
    print([h, f, k, fx, round(elapsed, 3), pos, drops], flush=True)
    call("consumer_stop", con, r=None)
    call("consumer_close", con, r=None)
    call("producer_close", src, r=None)
    call("profile_close", prof, r=None)


if __name__ == "__main__":
    load()
    for h, f in [(1080, 30), (1080, 24), (1080, 60), (2160, 30)]:
        for k in [1, 3, 5]:
            for fx in [False, True]:
                measure(h, f, k, fx)

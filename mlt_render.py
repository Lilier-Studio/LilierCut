from mlt_probe import *

load()
p = call("profile_init", "atsc_1080p_30")
src = call("factory_producer", p, "xml", graph(1080, 30, 3, True))
out = Path(temp.name) / "test.mp4"
con = call("factory_consumer", p, "avformat", str(out))
assert src and con
props = call("consumer_properties", con)
for k, v in [
    ("vcodec", "libx264"),
    ("acodec", "aac"),
    ("preset", "ultrafast"),
    ("real_time", "-1"),
    ("terminate_on_pause", "1"),
]:
    call("properties_set", props, k, v, r=C.c_int)
call("consumer_connect", con, call("producer_service", src), r=C.c_int)
call("consumer_start", con, r=C.c_int)
start = time.monotonic()
while not call("consumer_is_stopped", con, r=C.c_int) and time.monotonic() - start < 40:
    time.sleep(0.05)
call("consumer_stop", con, r=None)
call("consumer_close", con, r=None)
call("producer_close", src, r=None)
info = json.loads(
    sp.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,nb_frames,width,height",
            "-of",
            "json",
            str(out),
        ]
    )
)
print(info)
assert info["streams"][0]["nb_frames"] == "120"

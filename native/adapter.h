// FFmpeg frei0r filter interface. A failed native render must fail the job:
// f0r_update has no error return, and exporting an unfiltered frame is unsafe.
#include <bcrypt.h>
namespace bridge {
struct Info {
    const char *name, *author;
    int kind, model, api, major, minor, params;
    const char *description;
};
struct Control {
    const char *name;
    int type;
    const char *description;
};
struct RGBA {
    uint8_t r, g, b, a;
};
struct Instance {
    int width, height, fps, frame, length, mode;
    Host *host;
    Pixel *src, *dst;
    Pixel *reveal, *gradient;
    char options[8192];
};
[[noreturn]] static void fail(const char *reason) {
    fprintf(stderr, "Lilier AEX: %s\n", reason);
    fflush(stderr);
    ExitProcess(123);
}
static int digit(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    fail("invalid configuration");
}
template <typename T> static T read(const char *&p) {
    T v{};
    for (size_t i = 0; i < sizeof(T); i++) {
        int a = digit(*p++);
        int b = digit(*p++);
        ((uint8_t *)&v)[i] = 16 * a + b;
    }
    return v;
}
static Host *load(const char *digest, int w, int height) {
    wchar_t key[96] = L"LILIER_AEX_", path[32768];
    size_t start = wcslen(key);
    uint8_t expected[32], actual[32];
    for (int i = 0; i < 64; i++)
        key[start + i] = digest[i];
    for (auto &v : expected)
        v = read<uint8_t>(digest);
    DWORD n = GetEnvironmentVariableW(key, path, 32768);
    if (n < 4 || n >= 32768)
        fail("not authorized");
    const char *entries[] = {
        "entryPointFunc", "EntryPointFunc", "MainEntry",  "EffectMain",
        "main",           "PluginMain",     "FilterMain", "PluginDataEntryFunction"};
    int entry = path[0] - L'0';
    if (entry < 0 || entry >= int(sizeof(entries) / sizeof(*entries)))
        fail("entry");
    // Keep a read-only handle during verification and LoadLibrary.
    HANDLE file =
        CreateFileW(path + 1, GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    BCRYPT_ALG_HANDLE alg = nullptr;
    BCRYPT_HASH_HANDLE hash = nullptr;
    if (file == INVALID_HANDLE_VALUE ||
        BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, nullptr, 0) ||
        BCryptCreateHash(alg, &hash, nullptr, 0, nullptr, 0, 0))
        fail("open");
    uint8_t buf[65536];
    DWORD bytes;
    do {
        if (!ReadFile(file, buf, sizeof(buf), &bytes, nullptr) ||
            (bytes && BCryptHashData(hash, buf, bytes, 0)))
            fail("read");
    } while (bytes);
    if (BCryptFinishHash(hash, actual, 32, 0) || memcmp(expected, actual, 32))
        fail("file changed");
    BCryptDestroyHash(hash);
    BCryptCloseAlgorithmProvider(alg, 0);
    Host *host = lc_open(path + 1, entries[entry], w, height);
    CloseHandle(file);
    if (!host)
        fail("initialization");
    return host;
}
static bool range(const Param &p, double &lo, double &hi, double &value) {
    const auto &u = p.u;
    switch (p.type) {
    case Integer:
    case Fixed: {
        double scale = p.type == Fixed ? 65536. : 1.;
        lo = u.slider.min / scale;
        hi = u.slider.max / scale;
        value = u.slider.value / scale;
        break;
    }
    case Real:
        lo = u.real.min;
        hi = u.real.max;
        value = u.real.value;
        break;
    case Angle:
        lo = -3600;
        hi = 3600;
        value = u.angle.value / 65536.;
        break;
    case Checkbox:
        lo = 0;
        hi = 1;
        value = u.check.value;
        break;
    case Popup:
        lo = 1;
        hi = u.popup.count;
        value = u.popup.value;
        break;
    case Color:
        lo = 0;
        hi = 16777215;
        value = u.color.value.r * 65536 + u.color.value.g * 256 + u.color.value.b;
        break;
    default:
        return false;
    }
    return isfinite(lo) && isfinite(hi) && lo < hi && lo <= value && value <= hi;
}
static void set(Param &p, double v) {
    double lo, hi, def;
    if (!range(p, lo, hi, def) || !isfinite(v) || v < lo || v > hi)
        fail("invalid parameter");
    auto &u = p.u;
    switch (p.type) {
    case Integer:
        u.slider.value = (int)v;
        break;
    case Fixed:
        u.slider.value = (int)round(v * 65536);
        break;
    case Real:
        u.real.value = v;
        break;
    case Angle:
        u.angle.value = (int)round(v * 65536);
        break;
    case Checkbox:
        u.check.value = (int)v;
        break;
    case Popup:
        u.popup.value = (int)v;
        break;
    case Color: {
        int rgb = (int)v;
        u.color.value = {255, uint8_t(rgb >> 16), uint8_t(rgb >> 8), uint8_t(rgb)};
        break;
    }
    }
}
static void initialize(Instance &s) {
    const char *p = s.options;
    if (strlen(p) < 96)
        fail("missing configuration");
    const char *digest = p;
    p += 64;
    s.fps = read<int>(p);
    s.frame = read<int>(p);
    s.length = read<int>(p);
    s.mode = read<int>(p);
    if (s.mode < -1 || s.mode > 4 || s.fps < 1 || s.length < 1)
        fail("timing");
    if (s.mode > 0) {
        if (s.width % 2 || s.length < 3)
            fail("invalid cut");
        s.width /= 2;
    }
    s.host = load(digest, s.width, s.height);
    auto *h = s.host;
    if (s.mode && h->count > 1 && !strncmp(h->defs[1].name, "Completion", 32)) {
        for (int i = 2; i < h->count; i++) {
            auto &d = h->defs[i];
            if (d.type != Layer)
                continue;
            bool reveal = !strncmp(d.name, "Layer to Reveal", 32);
            bool gradient =
                !strncmp(d.name, "Gradient Layer", 32) ||
                (!strncmp(d.name, "Layer", 32) && !strncmp(h->defs[i - 1].name, "Gradient", 32));
            if (!reveal && !gradient)
                continue;
            auto &dest = reveal ? s.reveal : s.gradient;
            if (dest || newWorld(nullptr, s.width, s.height, 1, &d.u.layer))
                fail("layer");
            dest = d.u.layer.data;
            if (gradient) {
                // Supply a horizontal luminance ramp for CC gradient controls.
                for (int k = 0; k < s.width * s.height; k++) {
                    uint8_t v = 255 * (k % s.width) / (s.width > 1 ? s.width - 1 : 1);
                    dest[k] = {255, v, v, v};
                }
            }
        }
    }
    if (s.mode < 0) {
        for (int i = 1; i < h->count; i++) {
            auto &d = h->defs[i];
            double lo, hi, v;
            if (d.type == Point) {
                fprintf(stderr, "LC_POINT %d %.10g %.10g ", i, d.u.point.dx / 65536.,
                        d.u.point.dy / 65536.);
                for (char c : d.name) {
                    if (!c)
                        break;
                    fprintf(stderr, "%02x", (unsigned char)c);
                }
                fprintf(stderr, "\n");
            }
            if (!range(d, lo, hi, v))
                continue;
            fprintf(stderr, "LC_PARAM %d %d %.17g %.17g %.17g ", i, d.type, lo, hi, v);
            for (char c : d.name) {
                if (!c)
                    break;
                fprintf(stderr, "%02x", (unsigned char)c);
            }
            if (d.type == Popup && h->choices[i][0]) {
                fprintf(stderr, " ");
                for (char c : h->choices[i]) {
                    if (!c)
                        break;
                    fprintf(stderr, "%02x", (unsigned char)c);
                }
            }
            fprintf(stderr, "\n");
        }
    }
    while (*p) {
        int key = read<int>(p);
        double v = read<double>(p);
        int index = key % maxParams, axis = key / maxParams;
        if (index <= 0 || index >= h->count)
            fail("parameter index");
        if (axis) {
            if (axis > 2 || h->defs[index].type != Point || !(v >= 0 && v <= 100))
                fail("point");
            auto &point = h->defs[index].u.point;
            (axis == 1 ? point.x : point.y) =
                (int)round(v * (axis == 1 ? s.width : s.height) * 65536. / 100.);
        } else
            set(h->defs[index], v);
    }
    s.src = (Pixel *)calloc(s.width * s.height, 4);
    s.dst = (Pixel *)calloc(s.width * s.height, 4);
    if (!s.src || !s.dst)
        fail("allocation");
}
static uint8_t mul(int x, int a) {
    return (x * a + 127) / 255;
}
static uint8_t limit(int x) {
    return x > 255 ? 255 : x;
}
static uint8_t straight(int x, int a) {
    return a ? limit((255 * x + a / 2) / a) : 0;
}
static void update(Instance &s, const RGBA *in, RGBA *out) {
    if (!s.host)
        initialize(s);
    const int n = s.width * s.height;
    bool cut = s.mode > 0;
    auto &d = s.host->defs[1];
    bool wipe = s.host->count > 1 && !strncmp(d.name, "Completion", 32) &&
                (d.type == Fixed || d.type == Real);
    if (cut && !wipe)
        fail("missing Completion");
    if (cut || (s.mode < 0 && wipe)) {
        double lo, hi, v;
        if (!range(d, lo, hi, v))
            fail("Completion range");
        double t = fmin(1., fmax(0., s.frame / (s.length - 1.)));
        if (s.mode == 2)
            t = t * t * (3 - 2 * t);
        if (s.mode == 3)
            t = t * t;
        if (s.mode == 4)
            t = t * (2 - t);
        set(d, lo + (hi - lo) * t);
    }
    if (cut)
        memset(out, 0, n * 8);
    for (int i = 0; i < n; i++) {
        RGBA c = in[cut ? i + (i / s.width) * s.width : i];
        // Include solid black and a transparent edge for key/matte probes.
        if (s.mode < 0 && !wipe && i % s.width < 16)
            c = {0, 0, 0, uint8_t(i % s.width < 8 ? 0 : 255)};
        s.src[i] = cut ? Pixel{c.a, straight(c.r, c.a), straight(c.g, c.a), straight(c.b, c.a)}
                       : Pixel{c.a, mul(c.r, c.a), mul(c.g, c.a), mul(c.b, c.a)};
        if (cut && s.reveal) {
            auto b = in[i + (1 + i / s.width) * s.width];
            s.reveal[i] = {b.a, b.r, b.g, b.b};
        }
    }
    if (lc_render(s.host, s.src, s.dst, s.frame, s.length, s.fps))
        fail("render");
    int64_t alpha = 0, delta = 0;
    uint32_t mask = 2166136261u;
    for (int i = 0; i < n; i++) {
        Pixel p = s.dst[i];
        if (cut) {
            int k = i + (i / s.width) * s.width;
            RGBA b = in[k + s.width];
            int a = 255 - p.a;
            out[k] =
                s.frame == 0              ? in[k]
                : s.frame == s.length - 1 ? b
                : s.reveal
                    ? RGBA{p.r, p.g, p.b, p.a}
                    : RGBA{limit(mul(p.r, p.a) + mul(b.r, a)), limit(mul(p.g, p.a) + mul(b.g, a)),
                           limit(mul(p.b, p.a) + mul(b.b, a)), limit(p.a + mul(b.a, a))};
        } else {
            out[i] = {straight(p.r, p.a), straight(p.g, p.a), straight(p.b, p.a), p.a};
            if (s.mode < 0) {
                alpha += p.a;
                bool changed = memcmp(&p, s.src + i, 4) != 0;
                delta += changed;
                mask = (mask ^ uint32_t(changed)) * 16777619u;
            }
        }
    }
    if (s.mode < 0)
        fprintf(stderr, "LC_MASK %08x\n", mask);
    if (s.mode < 0)
        fprintf(stderr, "LC_FRAME %lld %lld\n", (long long)alpha, (long long)delta);
    s.frame++;
}
} // namespace bridge
using namespace bridge;
API int f0r_init() {
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    return 1;
}
API void f0r_deinit() {
}
API void f0r_get_plugin_info(Info *p) {
    *p = {"Lilier AEX", "Lilier Cut", 0, 1, 1, 1, 0, 1, "8-bit AEX adapter"};
}
API void f0r_get_param_info(Control *p, int) {
    *p = {"Config", 4, "Session and parameters"};
}
API Instance *f0r_construct(unsigned w, unsigned h) {
    auto *s = (Instance *)calloc(1, sizeof(Instance));
    if (s) {
        s->width = w;
        s->height = h;
    }
    return s;
}
API void f0r_destruct(Instance *s) {
    if (s) {
        lc::close(s->host);
        free(s->src);
        free(s->dst);
        free(s->reveal);
        free(s->gradient);
        free(s);
    }
}
API void f0r_set_param_value(Instance *s, char **v, int) {
    if (!v || !*v || strlen(*v) >= sizeof(s->options))
        fail("configuration too long");
    strcpy(s->options, *v);
}
API void f0r_get_param_value(Instance *s, char **v, int) {
    *v = s->options;
}
API void f0r_update(Instance *s, double, const RGBA *in, RGBA *out) {
    update(*s, in, out);
}

// CPU-only AEX adapter. Loaded by the isolated probe or FFmpeg, never Qt.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include "aex_abi.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>
#define API extern "C" __declspec(dllexport)
namespace lc {
constexpr int bad = 516, unsupported = 515, maxParams = 256, argb8 = 1650946657;
struct Host {
    HMODULE module;
    Entry call;
    In in;
    Out out;
    World output;
    Param defs[maxParams];
    Param *params[maxParams];
    char choices[maxParams][512];
    struct {
        int id;
        World *world;
    } inputs[maxParams];
    int inputCount;
    int count, flags2;
    bool global, sequence;
};
static int unavailable(...) {
    return unsupported;
}
static int privateCallback(...) {
    fprintf(stderr, "Lilier: private host callback\n");
    return unsupported;
}
static int ok(...) {
    return 0;
}
static int checkout(Host *h, int index, int time, int, int, Param *p) {
    if (!p || index < 0 || index >= h->count || (!index && time != h->in.time))
        return bad;
    *p = h->defs[index];
    return 0;
}
static int add(Host *h, int index, const Param *p) {
    if (!p || h->count >= maxParams || (index != -1 && index != h->count))
        return bad;
    char *names = h->choices[h->count];
    auto &v = h->defs[h->count++];
    v = *p;
    auto &u = v.u;
    switch (v.type) {
    case Integer:
    case Fixed:
        u.slider.value = u.slider.def;
        break;
    case Angle:
        u.angle.value = u.angle.def;
        break;
    case Checkbox:
        u.check.value = u.check.def;
        if (!v.name[0] && u.check.label)
            snprintf(v.name, sizeof(v.name), "%.31s", u.check.label);
        break;
    case Popup:
        u.popup.value = u.popup.def;
        if (u.popup.names) {
            snprintf(names, 512, "%.511s", u.popup.names);
            u.popup.names = names;
        }
        break;
    case Color:
        u.color.value = u.color.def;
        break;
    case Real:
        u.real.value = u.real.def;
        break;
    case Arbitrary:
        // Unedited custom controls use the plug-in's own default handle.
        u.arbitrary.value = u.arbitrary.def;
        break;
    case Point:
        u.point.x = int((double)u.point.dx * h->in.width / 100);
        u.point.y = int((double)u.point.dy * h->in.height / 100);
        break;
    case Point3:
        u.point3.x = u.point3.dx * h->in.width / 100;
        u.point3.y = u.point3.dy * h->in.height / 100;
        u.point3.z = u.point3.dz * h->in.width / 100;
        break;
    }
    return 0;
}
static Handle newHandle(size_t n) {
    if (n > 512u * 1024 * 1024)
        return nullptr;
    auto p = (Handle)calloc(2, sizeof(void *));
    if (!p)
        return nullptr;
    p[0] = calloc(1, n ? n : 1);
    if (!*p) {
        free(p);
        return nullptr;
    }
    memcpy(p + 1, &n, sizeof(n));
    return p;
}
static void *lock(Handle h) {
    return h ? *h : nullptr;
}
static void unlock(Handle) {
}
static void dispose(Handle h) {
    if (h) {
        free(*h);
        free(h);
    }
}
static size_t handleSize(Handle h) {
    size_t n = 0;
    if (h)
        memcpy(&n, h + 1, sizeof(n));
    return n;
}
static int resizeHandle(size_t n, Handle *h) {
    if (!h || !*h || n > 512u * 1024 * 1024)
        return bad;
    void *p = realloc(**h, n ? n : 1);
    if (!p)
        return 4;
    **h = p;
    memcpy(*h + 1, &n, sizeof(n));
    return 0;
}
static int newWorld(void *, int w, int h, int flags, World *out) {
    if (!out || w <= 0 || h <= 0 || w > 16384 || h > 16384 || (flags & 2) || w * h > 33554432)
        return bad;
    *out = {};
    out->flags = 2;
    out->width = w;
    out->height = h;
    out->stride = w * 4;
    out->data = (Pixel *)calloc(w * h, sizeof(Pixel));
    out->extent = {0, 0, w, h};
    out->aspect = {1, 1};
    return out->data ? 0 : 4;
}
static int createWorld(void *ref, int w, int h, char clear, int fmt, World *out) {
    return fmt == argb8 ? newWorld(ref, w, h, clear, out) : unsupported;
}
static int disposeWorld(void *, World *w) {
    if (w) {
        free(w->data);
        *w = {};
    }
    return 0;
}
static int getFormat(World *w, int *v) {
    if (!w || !v)
        return bad;
    *v = argb8;
    return 0;
}
static int pixelData(World *w, Pixel *in, Pixel **p) {
    if (!w || !p)
        return bad;
    *p = in ? in : w->data;
    return 0;
}
static Pixel *at(World *w, int x, int y) {
    if (!w || !w->data || x < 0 || y < 0 || x >= w->width || y >= w->height)
        return nullptr;
    return (Pixel *)((char *)w->data + y * w->stride) + x;
}
static Box clip(World *w, const Box *b) {
    Box r = {0, 0, w->width, w->height};
    if (b) {
        if (b->l > 0)
            r.l = b->l;
        if (b->t > 0)
            r.t = b->t;
        if (b->r < r.r)
            r.r = b->r;
        if (b->b < r.b)
            r.b = b->b;
    }
    return r;
}
static int copy(void *, World *src, World *dst, Box *s, Box *d) {
    if (!src || !dst)
        return bad;
    auto a = clip(src, s), b = clip(dst, d);
    int w = a.r - a.l, h = a.b - a.t;
    if (w <= 0 || h <= 0 || w != b.r - b.l || h != b.b - b.t)
        return unsupported;
    for (int y = 0; y < h; ++y)
        memmove(at(dst, b.l, b.t + y), at(src, a.l, a.t + y), w * 4);
    return 0;
}
static int fill(void *, Pixel *p, Box *area, World *dst) {
    if (!dst)
        return bad;
    auto r = clip(dst, area);
    for (int y = r.t; y < r.b; y++)
        for (int x = r.l; x < r.r; x++)
            *at(dst, x, y) = p ? *p : Pixel{};
    return 0;
}
using PixelFn = int (*)(void *, int, int, Pixel *, Pixel *);
static int iterateOrigin(void *, int, int, World *src, Box *area, Pair *offset, void *ref,
                         PixelFn fn, World *dst) {
    if (!dst || !fn)
        return bad;
    auto r = clip(dst, area);
    Pair off = offset ? *offset : Pair{};
    for (int y = r.t; y < r.b; ++y)
        for (int x = r.l; x < r.r; ++x) {
            Pixel zero = {}, *p = at(src, x - off.x, y - off.y);
            int e = fn(ref, x, y, p ? p : &zero, at(dst, x, y));
            if (e)
                return e;
        }
    return 0;
}
static int iterate(void *h, int a, int b, World *src, Box *area, void *ref, PixelFn fn,
                   World *dst) {
    return iterateOrigin(h, a, b, src, area, nullptr, ref, fn, dst);
}
static int generic(int n, void *ref, int (*fn)(void *, int, int, int)) {
    if (n == -1)
        n = 1;
    if (!fn || n < 0 || n > 33554432)
        return bad;
    for (int i = 0; i < n; i++) {
        int e = fn(ref, 0, i, n);
        if (e)
            return e;
    }
    return 0;
}
static Fn handles[] = {Fn(newHandle), Fn(lock),       Fn(unlock),
                       Fn(dispose),   Fn(handleSize), Fn(resizeHandle)};
static Fn world1[] = {Fn(newWorld), Fn(disposeWorld)};
static Fn world2[] = {Fn(createWorld), Fn(disposeWorld), Fn(getFormat)};
static Fn pixels[] = {Fn(pixelData), Fn(unavailable), Fn(unavailable)};
static Fn iter8[] = {Fn(iterate), Fn(iterateOrigin), Fn(unavailable), Fn(iterateOrigin),
                     Fn(generic)};
struct Sampling {
    int rx, ry, area;
    World *src;
    int edge;
};
static int nearest(void *, int x, int y, Sampling *s, Pixel *out) {
    if (!s || !out)
        return bad;
    auto p = at(s->src, (int)floor(x / 65536. + 0.5), (int)floor(y / 65536. + 0.5));
    *out = p ? *p : Pixel{};
    return 0;
}
static int sample(void *, int x, int y, Sampling *s, Pixel *out) {
    if (!s || !out)
        return bad;
    int ix = x >> 16, iy = y >> 16;
    double dx = (x & 65535) / 65536., dy = (y & 65535) / 65536.;
    double channels[4] = {};
    for (int j = 0; j < 2; j++)
        for (int i = 0; i < 2; i++) {
            auto p = (uint8_t *)at(s->src, ix + i, iy + j);
            if (p)
                for (int k = 0; k < 4; k++)
                    channels[k] += p[k] * (i ? dx : 1 - dx) * (j ? dy : 1 - dy);
        }
    for (int k = 0; k < 4; k++)
        ((uint8_t *)out)[k] = (uint8_t)(channels[k] + 0.5);
    return 0;
}
// Integrate the requested box over pixel cells. Out-of-bounds samples
// contribute transparent black. Bound work for singular warp coordinates.
static int areaSample(void *ref, int x, int y, Sampling *s, Pixel *out) {
    if (!s || !out || !s->src)
        return bad;
    if (s->rx <= 32768 && s->ry <= 32768)
        return sample(ref, x, y, s, out);
    double cx = x / 65536. + 0.5, cy = y / 65536. + 0.5;
    double rx = fmax(0.5, s->rx / 65536.), ry = fmax(0.5, s->ry / 65536.);
    double l = cx - rx, r = cx + rx, t = cy - ry, b = cy + ry;
    int left = (int)fmax(0, floor(l)), right = (int)fmin(s->src->width, ceil(r));
    int top = (int)fmax(0, floor(t)), bottom = (int)fmin(s->src->height, ceil(b));
    int sx = 1 + (right - left) / 32, sy = 1 + (bottom - top) / 32;
    double sum[4] = {};
    for (int j = top; j < bottom; j += sy) {
        double dy = fmin(fmin(j + sy, bottom), b) - fmax(j, t);
        for (int i = left; i < right; i += sx) {
            double dx = fmin(fmin(i + sx, right), r) - fmax(i, l);
            auto p = (uint8_t *)at(s->src, i + (int)(dx / 2), j + (int)(dy / 2));
            if (p)
                for (int k = 0; k < 4; k++)
                    sum[k] += p[k] * dx * dy;
        }
    }
    for (int k = 0; k < 4; k++)
        ((uint8_t *)out)[k] = (uint8_t)(sum[k] / (4 * rx * ry) + 0.5);
    return 0;
}
static int registerPlugin(void *, const char *, int *id) {
    static LONG next = 0;
    if (!id)
        return bad;
    *id = InterlockedIncrement(&next);
    return 0;
}
static Fn sampling[] = {Fn(nearest), Fn(sample), Fn(areaSample)};
static Fn fills[] = {Fn(fill),        Fn(unavailable), Fn(unavailable), Fn(unavailable),
                     Fn(unavailable), Fn(unavailable), Fn(unavailable)};
static Fn utility3[25], utility4[30];
static int getColor(void *, const Param *p, float *dest) {
    if (!p || !dest || p->type != Color)
        return bad;
    const auto *src = (const uint8_t *)&p->u.color.value;
    for (int i = 0; i < 4; i++)
        dest[i] = src[i] / 255.f;
    return 0;
}
static int getPoint(void *, const Param *p, double *dest) {
    if (!p || !dest || p->type != Point)
        return bad;
    dest[0] = p->u.point.x / 65536.;
    dest[1] = p->u.point.y / 65536.;
    return 0;
}
static int getAngle(void *, const Param *p, double *dest) {
    if (!p || !dest || p->type != Angle)
        return bad;
    *dest = p->u.angle.value / 65536.;
    return 0;
}
static int engine(char *result) {
    if (!result)
        return bad;
    *result = 1;
    return 0;
}
// A filter instance represents one 2D layer with the same clock as its effect.
// The renderer has no project, active viewer or 3D camera.
struct Time {
    int value;
    unsigned scale;
};
static int effectLayer(Host *h, Host **out) {
    if (!h || !out)
        return bad;
    *out = h;
    return 0;
}
static int effectTime(Host *h, int value, unsigned scale, Time *out) {
    if (!h || !scale || !out)
        return bad;
    *out = {value, scale};
    return 0;
}
static int camera(Host *, const Time *, void **out) {
    if (!out)
        return bad;
    *out = nullptr;
    return 0;
}
static int layerTime(Host *h, int, Time *out) {
    return h ? effectTime(h, h->in.time, h->in.scale, out) : bad;
}
static int layerStart(Host *h, int, Time *out) {
    return h ? effectTime(h, 0, h->in.scale, out) : bad;
}
static int layerDuration(Host *h, int, Time *out) {
    return h ? effectTime(h, h->in.total, h->in.scale, out) : bad;
}
template <class T, int result> static int layerValue(Host *h, T *out) {
    if (!h || !out)
        return bad;
    *out = result;
    return 0;
}
static int effectRef(int, Host *h, Host **out) {
    return effectLayer(h, out);
}
static int layerAt(Host *h, int index, Host **out) {
    return index == 0 ? effectLayer(h, out) : bad;
}
// Effect and stream refs are borrowed views into this single render instance.
// Optional light/texture layers have no associated layer ID until connected.
struct StreamValue {
    Param *stream;
    union {
        int layerID;
        double channels[4];
    } value;
};
static int effectStream(int, Host *h, int i, Param **out) {
    if (!h || !out || i < 0 || i >= h->count)
        return bad;
    *out = h->defs + i;
    return 0;
}
static int streamCount(Host *h, int *out) {
    if (!h || !out)
        return bad;
    *out = h->count;
    return 0;
}
static int streamValue(int, Param *p, int, const Time *, char, StreamValue *out) {
    if (!p || !out)
        return bad;
    *out = {};
    out->stream = p;
    switch (p->type) {
    case Layer:
        out->value.layerID = p->u.layer.data ? 1 : 0;
        break;
    case Fixed:
        out->value.channels[0] = p->u.slider.value / 65536.;
        break;
    case Integer:
        out->value.channels[0] = p->u.slider.value;
        break;
    case Real:
        out->value.channels[0] = p->u.real.value;
        break;
    case Angle:
        out->value.channels[0] = p->u.angle.value / 65536.;
        break;
    case Checkbox:
        out->value.channels[0] = p->u.check.value;
        break;
    case Popup:
        out->value.channels[0] = p->u.popup.value;
        break;
    case Point:
        return getPoint(nullptr, p, out->value.channels);
    default:
        return unsupported;
    }
    return 0;
}
static Fn stream2[22], effect2[17];
static int compRate(Host *h, double *out) {
    if (!h || !out)
        return bad;
    *out = h->in.scale;
    return 0;
}
static int shutter(Host *h, Pair *angle, Pair *phase) {
    if (!h || !angle || !phase)
        return bad;
    *angle = {0, 1};
    *phase = {0, 1};
    return 0;
}
static Fn comp5[30];
static Fn item6[26];
static int dimensions(Host *h, int *width, int *height) {
    if (!h || !width || !height)
        return bad;
    *width = h->in.width;
    *height = h->in.height;
    return 0;
}
static int aspect(Host *h, Pair *ratio) {
    if (!h || !ratio)
        return bad;
    *ratio = h->in.aspect;
    return 0;
}
static int duration(Host *h, Time *out) {
    return layerDuration(h, 0, out);
}
static int currentTime(Host *h, Time *out) {
    return layerTime(h, 0, out);
}
// A fixed centered virtual camera for our square-pixel, flat 2D composition.
static int cameraMatrix(Host *h, const Time *, double *matrix, double *distance, short *width,
                        short *height) {
    if (!h || !matrix || !width || !height || !distance)
        return bad;
    *width = short(h->in.width);
    *height = short(h->in.height);
    *distance = *width * 50. / 36.;
    memset(matrix, 0, 16 * sizeof(double));
    matrix[0] = matrix[5] = matrix[10] = matrix[15] = 1;
    matrix[12] = *width / 2.;
    matrix[13] = *height / 2.;
    matrix[14] = -*distance;
    return 0;
}
static Fn pfInterface[] = {Fn(effectLayer), Fn(effectRef), Fn(effectTime), Fn(camera),
                           Fn(cameraMatrix)};
// Suites 5 and 7 share the read-only slots below. The two additional label
// operations and host mutations report unavailable in this render process.
static Fn layer5[48];
static Fn app4[11], colorSuite[] = {Fn(getColor)}, pointSuite[] = {Fn(getPoint)},
                    angleSuite[] = {Fn(getAngle)};
static Fn effectUI[] = {Fn(ok)}; // no native options button in the render process
// Our RGBA8 working space is display-referred RGB, with no view transform.
// This immutable profile is shared. ICC import/export is not supported.
static const float rgbGamma = 2.2f;
static int workingProfile(int, Host *, void **profile) {
    if (!profile)
        return bad;
    *profile = const_cast<float *>(&rgbGamma);
    return 0;
}
static int profileGamma(const void *profile, float *out) {
    if (profile != &rgbGamma || !out)
        return bad;
    *out = rgbGamma;
    return 0;
}
static int disposeProfile(const void *profile) {
    return profile == &rgbGamma ? 0 : bad;
}
static Fn colorSettings2[] = {
    Fn(unavailable), Fn(layerValue<char, 0>), Fn(unavailable), Fn(workingProfile),
    Fn(unavailable), Fn(unavailable), Fn(unavailable), Fn(disposeProfile),
    Fn(profileGamma), Fn(layerValue<char, 1>)};
struct Composite {
    int mode, seed;
    unsigned char opacity, rgbOnly;
    unsigned short opacity16;
};
static int transfer(void *, int, int flags, int field, const Box *area, World *src,
                    const Composite *mode, void *mask, int dx, int dy, World *dst) {
    if (!src || !dst || !mode)
        return bad;
    // Full-frame, premultiplied RGBA8 only. Screen and Add operate directly
    // on the associated channels. Alpha is the union of the two coverages.
    constexpr int add = 4, screen = 6;
    if (flags || field || mask || mode->rgbOnly || src->data == dst->data ||
        (mode->mode != screen && mode->mode != add))
        return unsupported;
    Box r = clip(src, area);
    if (dx || dy || r.l || r.t || r.r != dst->width || r.b != dst->height ||
        !src->data || !dst->data)
        return unsupported;
    auto combine = [mode](int a, int b, bool alpha = false) -> unsigned char {
        a = (a * mode->opacity + 127) / 255;
        if (alpha || mode->mode == screen)
            return a + b - (a * b + 127) / 255;
        return a + b > 255 ? 255 : a + b;
    };
    for (int y = 0; y < r.b; ++y)
        for (int x = 0; x < r.r; ++x) {
            auto s = at(src, x, y);
            auto d = at(dst, x, y);
            *d = {combine(s->a, d->a, true), combine(s->r, d->r),
                  combine(s->g, d->g), combine(s->b, d->b)};
        }
    return 0;
}
static Fn transform[] = {Fn(unavailable), Fn(unavailable), Fn(unavailable), Fn(copy),
                         Fn(copy),        Fn(transfer), Fn(unavailable)};
static Fn ansi[] = {Fn(atan), Fn(atan2),   Fn(ceil),   Fn(cos),   Fn(exp),  Fn(fabs), Fn(floor),
                    Fn(fmod), Fn(hypot),   Fn(log),    Fn(log10), Fn(pow),  Fn(sin),  Fn(sqrt),
                    Fn(tan),  Fn(sprintf), Fn(strcpy), Fn(asin),  Fn(acos), nullptr};
static int acquire(const char *name, int version, Fn **out) {
    if (!name || !out)
        return bad;
    *out = nullptr;
    struct Suite {
        const char *name;
        int version;
        Fn *api;
    };
    static const Suite suites[] = {{"PF ColorParamSuite", 1, colorSuite},
                                   {"AEGP PF Interface Suite", 1, pfInterface},
                                   {"AEGP Layer Suite", 11, layer5},
                                   {"AEGP Layer Suite", 13, layer5},
                                   {"PF Color Settings Suite", 3, colorSettings2},
                                   {"AEGP Stream Suite", 7, stream2},
                                   {"AEGP Effect Suite", 2, effect2},
                                   {"AEGP Comp Suite", 11, comp5},
                                   {"AEGP Item Suite", 10, item6},
                                   {"PF PointParamSuite", 1, pointSuite},
                                   {"PF AngleParamSuite", 1, angleSuite},
                                   {"PF AE App Suite", 6, app4},
                                   {"AEGP Utility Suite", 7, utility3},
                                   {"AEGP Utility Suite", 10, utility4},
                                   {"PF Sampling8 Suite", 1, sampling},
                                   {"PF Fill Matte Suite", 2, fills},
                                   {"PF Effect UI Suite", 1, effectUI},
                                   {"PF Handle Suite", 2, handles},
                                   {"PF World Suite", 1, world1},
                                   {"PF World Suite", 2, world2},
                                   {"PF Pixel Data Suite", 1, pixels},
                                   {"PF Iterate8 Suite", 1, iter8},
                                   {"PF Iterate8 Suite", 2, iter8},
                                   {"PF World Transform Suite", 1, transform},
                                   {"PF ANSI Suite", 1, ansi}};
    for (auto &s : suites)
        if (version == s.version && !strcmp(name, s.name)) {
            *out = s.api;
            return 0;
        }
    fprintf(stderr, "Lilier: unsupported suite %.96s v%d\n", name, version);
    fflush(stderr);
    return unsupported;
}
static int equal(const char *a, const char *b) {
    return a && b && !strcmp(a, b);
}
static int allocBlock(size_t n, void **p) {
    *p = calloc(1, n);
    return *p ? 0 : 4;
}
static int freeBlock(void *p) {
    free(p);
    return 0;
}
static int reallocBlock(void *p, size_t n, void **q) {
    *q = realloc(p, n);
    return *q ? 0 : 4;
}
static Fn basic[] = {Fn(acquire),   Fn(ok),           Fn(equal),      Fn(allocBlock),
                     Fn(freeBlock), Fn(reallocBlock), Fn(unavailable)};
static Fn utils[96];
static int platformData(Host *h, int which, void *out) {
    if (!h || !out)
        return bad;
    switch (which) {
    case 0:
        *static_cast<HWND *>(out) = nullptr;
        return 0;
    case 4:
        *static_cast<HMODULE *>(out) = h->module;
        return 0;
    default:
        return unsupported;
    }
}
static int getCallback(void *, int, int, int id, Fn *out) {
    if (!out || id <= 0 || id > 30)
        return bad;
    int index = id <= 14   ? id - 1
                : id <= 22 ? 46 + id - 15
                : id <= 28 ? 14 + id - 23
                           : 56 + id - 29;
    *out = utils[index];
    return *out == Fn(unavailable) ? unsupported : 0;
}
static BOOL CALLBACK initializeSuites(PINIT_ONCE, PVOID, PVOID *) {
    for (auto &f : item6)
        f = Fn(unavailable);
    item6[5] = Fn(layerValue<int, 2>);
    item6[9] = Fn(layerValue<int, 1>);
    item6[10] = Fn(layerValue<int, 16>);
    item6[14] = Fn(duration);
    item6[15] = Fn(currentTime);
    item6[16] = Fn(dimensions);
    item6[17] = Fn(aspect);
    for (auto &f : comp5)
        f = Fn(unavailable);
    comp5[0] = comp5[1] = Fn(effectLayer);
    comp5[6] = Fn(layerValue<int, 0>);
    comp5[7] = Fn(compRate);
    comp5[9] = Fn(shutter);
    for (auto &f : stream2)
        f = Fn(unavailable);
    for (auto &f : effect2)
        f = Fn(unavailable);
    stream2[4] = Fn(streamCount);
    stream2[5] = Fn(effectStream);
    stream2[7] = stream2[14] = Fn(ok);
    stream2[13] = Fn(streamValue);
    effect2[0] = Fn(layerValue<int, 1>);
    effect2[8] = Fn(ok);
    for (auto &f : layer5)
        f = Fn(unavailable);
    layer5[0] = Fn(layerValue<int, 1>);
    layer5[1] = Fn(layerAt);
    layer5[3] = layer5[28] = Fn(layerValue<int, 0>);
    layer5[4] = layer5[6] = Fn(effectLayer);
    layer5[5] = Fn(layerValue<int, 1>);
    layer5[8] = Fn(layerValue<int, 2>);
    layer5[10] = Fn(layerValue<int, 1>);
    layer5[12] = layer5[30] = Fn(layerValue<char, 1>);
    layer5[13] = layer5[29] = Fn(layerValue<char, 0>);
    layer5[14] = Fn(layerTime);
    layer5[15] = Fn(layerStart);
    layer5[16] = Fn(layerDuration);
    layer5[37] = Fn(layerValue<int, 1>);
    for (auto &f : utils)
        f = Fn(unavailable);
    for (auto &f : utility3)
        f = Fn(unavailable);
    for (auto &f : utility4)
        f = Fn(unavailable);
    for (auto &f : app4)
        f = Fn(unavailable);
    app4[5] = Fn(engine);
    utility3[7] = utility4[8] = Fn(registerPlugin);
    utils[0] = Fn(ok);
    utils[1] = Fn(sample);
    utils[2] = Fn(areaSample);
    utils[4] = Fn(ok);
    utils[24] = Fn(getCallback);
    utils[8] = Fn(copy);
    utils[9] = Fn(fill);
    utils[11] = Fn(iterate);
    utils[14] = Fn(newWorld);
    utils[15] = Fn(disposeWorld);
    utils[16] = Fn(iterateOrigin);
    memcpy(utils + 20, handles, 4 * sizeof(Fn));
    memcpy(utils + 26, ansi, sizeof(ansi));
    utils[54] = Fn(platformData);
    utils[55] = Fn(handleSize);
    utils[56] = Fn(iterateOrigin);
    utils[57] = Fn(generic);
    utils[58] = Fn(resizeHandle);
    utils[66] = Fn(pixelData);
    return TRUE;
}
static void callbacks(In &in) {
    static INIT_ONCE once = INIT_ONCE_STATIC_INIT;
    InitOnceExecuteOnce(&once, initializeSuites, nullptr, nullptr);
    // Some built-in effects call private host callbacks during global setup.
    // Fail the request explicitly rather than dereferencing a null pointer.
    for (auto &f : in.interact)
        f = Fn(unavailable);
    for (int i = 12; i < 22; ++i)
        in.interact[i] = Fn(privateCallback);
    in.interact[0] = Fn(checkout);
    in.interact[1] = Fn(ok);
    in.interact[2] = Fn(add);
    in.interact[3] = in.interact[4] = in.interact[5] = Fn(ok);
    in.basic = basic;
    in.utils = utils;
}
static int send(Host *h, int cmd, void *extra = nullptr) {
    auto &in = h->in;
    auto &out = h->out;
    out = {};
    out.width = in.width;
    out.height = in.height;
    out.global = in.global;
    out.sequence = in.sequence;
    out.frame = in.frame;
    int err = h->call(cmd, &in, &out, cmd >= Sequence && cmd <= End ? h->params : nullptr,
                      cmd >= Begin && cmd <= End ? &h->output : nullptr, extra);
    if (err || (out.flags & 256)) {
        fprintf(stderr, "Lilier: cmd=%d error=%d %.255s\n", cmd, err, out.message);
        fflush(stderr);
        return err ? err : bad;
    }
    return 0;
}
static void close(Host *h) {
    if (!h)
        return;
    if (h->sequence)
        send(h, CloseSequence);
    if (h->global)
        send(h, Shutdown);
    // Some modules keep thread-local destructors. Leave them mapped until
    // the dedicated process exits, after dispatching the setdown commands.
    disposeWorld(nullptr, &h->output);
    disposeWorld(nullptr, &h->defs[0].u.layer);
    free(h);
}
// PF_PluginDataCB: accept a single registered effect, never command or general plug-ins.
static int registerEffect(Host *h, const char *, const char *, const char *, const char *entry,
                          int kind, int, int, int) {
    if (!h || h->call || !entry || kind != 0x65464b54 || strnlen(entry, 128) >= 128)
        return unsupported;
    h->call = (Entry)GetProcAddress(h->module, entry);
    return h->call ? 0 : bad;
}
static int setup(Host *h, const wchar_t *path, const char *entry, int w, int height) {
    h->module = LoadLibraryExW(path, nullptr,
                               LOAD_LIBRARY_SEARCH_SYSTEM32 | LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR);
    if (!h->module) {
        fprintf(stderr, "LoadLibrary error %lu\n", GetLastError());
        return bad;
    }
    auto address = GetProcAddress(h->module, entry);
    if (address && !strcmp(entry, "PluginDataEntryFunction")) {
        using Register =
            int (*)(Host *, decltype(&registerEffect), Fn *, const char *, const char *);
        int code = Register(address)(h, registerEffect, basic, "Lilier Cut", "0.3.19");
        if (code || !h->call) {
            fprintf(stderr, "Lilier: registration failed (%d)\n", code);
            return bad;
        }
    } else {
        h->call = (Entry)address;
    }
    if (!h->call)
        return bad;
    In &in = h->in;
    callbacks(in);
    in.ref = h;
    in.quality = 1;
    in.major = 13;
    in.minor = 29;
    in.app = 0x4c696c43; // LilC, not an Adobe application ID
    in.scale = 30;
    in.step = in.localStep = 1;
    in.total = 30;
    in.width = w;
    in.height = height;
    in.extent = {0, 0, w, height};
    in.downX = in.downY = in.aspect = {1, 1};
    for (int i = 0; i < maxParams; i++)
        h->params[i] = h->defs + i;
    h->count = 1;
    if (newWorld(nullptr, w, height, 1, &h->defs[0].u.layer) ||
        newWorld(nullptr, w, height, 1, &h->output))
        return 4;
    if (send(h, Global))
        return bad;
    h->global = true;
    in.global = h->out.global;
    h->flags2 = h->out.flags2;
    if (send(h, Parameters))
        return bad;
    if (h->count != h->out.count) {
        fprintf(stderr, "Lilier: params %d/%d\n", h->count, h->out.count);
        return bad;
    }
    in.count = h->count;
    if (send(h, Sequence))
        return bad;
    h->sequence = true;
    in.sequence = h->out.sequence;
    return 0;
}
static int checkoutLayer(Host *h, int index, int id, Request *, int time, int, int, Checkout *out) {
    if (index < 0 || index >= h->count || h->defs[index].type != Layer ||
        h->inputCount >= maxParams || time != h->in.time || !out)
        return unsupported;
    *out = {};
    out->aspect = {1, 1};
    auto &world = h->defs[index].u.layer;
    // A layer selector with no source has an empty extent and no pixels.
    bool present =
        !index || (world.data && world.width > 0 && world.height > 0 && world.stride > 0);
    h->inputs[h->inputCount++] = {id, present ? &world : nullptr};
    if (present) {
        out->result = out->maximum = world.extent;
        out->width = world.width;
        out->height = world.height;
    }
    return 0;
}
static int inputPixels(Host *h, int id, World **out) {
    if (!out)
        return bad;
    for (int i = h->inputCount - 1; i >= 0; --i)
        if (h->inputs[i].id == id) {
            *out = h->inputs[i].world;
            return 0;
        }
    return bad;
}
static int outputPixels(Host *h, World **out) {
    *out = &h->output;
    return 0;
}
static int render(Host *h) {
    h->inputCount = 0;
    if (!(h->flags2 & 1024)) {
        if (send(h, Begin))
            return bad;
        h->in.frame = h->out.frame;
        int e = h->out.width == h->in.width && h->out.height == h->in.height ? send(h, Render)
                                                                             : unsupported;
        send(h, End);
        h->in.frame = nullptr;
        return e;
    }
    Fn pre[] = {Fn(checkoutLayer), Fn(ok)}, smart[] = {Fn(inputPixels), Fn(ok), Fn(outputPixels)};
    PreInput req = {};
    req.request.rect = h->in.extent;
    req.request.channels = 15;
    req.depth = 8;
    PreOutput resp = {};
    PreExtra p = {&req, &resp, pre};
    int e = send(h, PreRender, &p);
    if (!e) {
        RenderInput in = {req.request, 8, resp.data};
        RenderExtra r = {&in, smart};
        e = send(h, SmartRender, &r);
    }
    if (resp.dispose)
        resp.dispose(resp.data);
    return e;
}
} // namespace lc
using namespace lc;
static Host *lc_open(const wchar_t *path, const char *entry, int w, int height) {
    auto h = (Host *)calloc(1, sizeof(Host));
    if (!h)
        return nullptr;
    if (setup(h, path, entry, w, height)) {
        lc::close(h);
        return nullptr;
    }
    return h;
}
static int lc_render(Host *h, const Pixel *input, Pixel *output, int frame, int length, int fps) {
    auto &in = h->in;
    in.time = frame;
    in.total = length;
    in.scale = fps;
    size_t n = in.width * in.height * 4;
    memcpy(h->defs[0].u.layer.data, input, n);
    memset(h->output.data, 0, n);
    int e = render(h);
    if (!e)
        memcpy(output, h->output.data, n);
    return e;
}
#include "adapter.h"

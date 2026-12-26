// Minimal Windows x64 effect ABI. No Adobe SDK or host libraries are linked.
// Field order checked against after-effects-sys bindings_win.rs (PF_*).
#pragma once
#include <stddef.h>
#include <stdint.h>

namespace lc {
using Handle = void **;
using Fn = void (*)();
struct Box {
    int l, t, r, b;
};
struct Pair {
    int x, y;
};
struct Pixel {
    uint8_t a, r, g, b;
};
struct World {
    void *reserved[2];
    int flags;
    Pixel *data;
    int stride, width, height;
    Box extent;
    void *platform;
    int r1;
    void *r4;
    Pair aspect;
    void *r2;
    int originX, originY, r3, defaultLayer;
};
struct Slider {
    int value;
    char text[64];
    int lo, hi, min, max, def;
};
struct FloatSlider {
    double value, phase;
    char text[32];
    float lo, hi, min, max, def;
    short precision, display;
    int flags;
    float tolerance;
    char useExponent;
    float exponent;
};
union Value {
    World layer;
    Slider slider;
    FloatSlider real;
    struct {
        short id, pad;
        Handle def, value;
        void *ref;
    } arbitrary;
    struct {
        int value, def, lo, hi;
    } angle;
    struct {
        int value;
        char def;
        const char *label;
    } check;
    struct {
        int value;
        short count, def;
        const char *names;
    } popup;
    struct {
        Pixel value, def;
    } color;
    struct {
        int x, y, flags, dx, dy;
    } point;
    struct {
        double x, y, z, dx, dy, dz;
    } point3;
};
struct Param {
    int id, ui;
    short width, height;
    int type;
    char name[32];
    int flags, unused;
    Value u;
};
struct Sound {
    double rate;
    short channels, format, size;
    int samples;
    void *data;
};
struct In {
    Fn interact[22];
    Fn *utils;
    void *ref;
    int quality;
    short major, minor;
    int serial, app, count, reserved, cpu, fpu;
    int time, step, total, localStep, scale, field, shutter, width, height;
    Box extent;
    Pair origin, downX, downY, aspect;
    int flags;
    Handle global, sequence, frame;
    int start, duration, samples;
    Sound audio;
    Fn *basic;
    Pair preOrigin;
    int phase;
};
struct Out {
    int version;
    char name[32];
    Handle global;
    int count;
    Handle sequence;
    int flatSize;
    Handle frame;
    int width, height;
    Pair origin;
    int flags;
    char message[256];
    int start, duration;
    Sound audio;
    int flags2;
};
struct Request {
    Box rect;
    int field, channels, preserve, reserved[4];
};
struct PreInput {
    Request request;
    short depth;
    void *gpu;
    int backend, device;
};
struct PreOutput {
    Box result, maximum;
    char solid, reserved;
    short flags;
    void *data;
    void (*dispose)(void *);
};
struct Checkout {
    Box result, maximum;
    Pair aspect;
    int solid, width, height, reserved[6];
};
struct RenderInput {
    Request request;
    short depth;
    void *data, *gpu;
    int backend, device;
};
struct PreExtra {
    PreInput *input;
    PreOutput *output;
    Fn *callbacks;
};
struct RenderExtra {
    RenderInput *input;
    Fn *callbacks;
};
using Entry = int (*)(int, In *, Out *, Param **, World *, void *);
static_assert(sizeof(void *) == 8 && sizeof(World) == 120 && sizeof(Param) == 176);
static_assert(offsetof(In, basic) == 384 && offsetof(Out, message) == 100);
enum Command {
    Global = 1,
    Shutdown = 3,
    Parameters = 4,
    Sequence = 5,
    CloseSequence = 8,
    Begin = 10,
    Render = 11,
    End = 12,
    PreRender = 23,
    SmartRender = 24
};
enum Type {
    Layer = 0,
    Integer = 1,
    Fixed = 2,
    Angle = 3,
    Checkbox = 4,
    Color = 5,
    Point = 6,
    Popup = 7,
    Real = 10,
    Arbitrary = 11,
    Point3 = 18
};
} // namespace lc

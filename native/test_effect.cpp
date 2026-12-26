// Synthetic effect for the optional Windows x64 native regression.
// Deliberately has no dependency on a third-party SDK or plug-in installation.
#include "aex_abi.h"
#include <string.h>

using namespace lc;

// The host reads the win64 code-property marker and entry point before launch.
extern "C" __declspec(dllexport) const char testEntry[] = "MIB84668________EffectMain";

// Exercise the subset used by a glow applied to a transparent precomposition.
static bool checkComposite(In *in) {
    using Acquire = int (*)(const char *, int, Fn **);
    auto acquire = Acquire(in->basic[0]);
    Fn *layers = nullptr, *colors = nullptr, *world = nullptr;
    if (acquire("AEGP Layer Suite", 13, &layers) ||
        acquire("PF Color Settings Suite", 3, &colors) ||
        acquire("PF World Transform Suite", 1, &world))
        return false;
    void *comp = nullptr, *profile = nullptr;
    float gamma = 0;
    if (((int (*)(void *, void **))layers[6])(in->ref, &comp) || !comp ||
        ((int (*)(int, void *, void **))colors[3])(1, comp, &profile) || !profile ||
        ((int (*)(const void *, float *))colors[8])(profile, &gamma) || gamma != 2.2f ||
        ((int (*)(const void *))colors[7])(profile))
        return false;
    struct Mode {
        int mode, seed;
        uint8_t opacity, rgbOnly;
        uint16_t depth;
    } mode = {6, 0, 255, 0, 0};
    using Transfer = int (*)(void *, int, int, int, const Box *, World *, const Mode *,
                             void *, int, int, World *);
    Pixel src = {128, 128, 64, 0}, dst = {128, 128, 0, 64};
    World a = {}, b = {};
    a.width = a.height = b.width = b.height = 1;
    a.stride = b.stride = 4;
    a.data = &src;
    b.data = &dst;
    auto apply = [&]() {
        return Transfer(world[5])(in->ref, 0, 0, 0, nullptr, &a, &mode, nullptr, 0, 0, &b);
    };
    if (apply() || dst.a != 192 || dst.r != 192 || dst.g != 64 || dst.b != 64)
        return false;
    mode.mode = 4;
    mode.opacity = 128;
    if (apply() || dst.a != 208 || dst.r != 255 || dst.g != 96 || dst.b != 64)
        return false;
    mode.mode = 999;
    return apply() != 0;
}

extern "C" __declspec(dllexport) int EffectMain(int cmd, In *in, Out *out, Param **params,
                                                World *dest, void *) {
    if (cmd == Parameters) {
        Param p = {};
        p.type = Fixed;
        strcpy(p.name, "Completion");
        p.u.slider.max = p.u.slider.hi = 65536;
        out->count = 2;
        using Add = int (*)(void *, int, const Param *);
        return Add(in->interact[2])(in->ref, -1, &p);
    }
    if (cmd == Render) {
        if (!checkComposite(in))
            return 516;
        int t = params[1]->u.slider.value;
        auto &src = params[0]->u.layer;
        for (int i = 0; i < src.width * src.height; ++i) {
            dest->data[i] = src.data[i];
            dest->data[i].a = uint8_t((255 * (65536 - t) + 32768) / 65536);
        }
    }
    return 0;
}

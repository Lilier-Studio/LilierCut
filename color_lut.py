"""RGB-fastest .cube reader and matched GPU/CPU trilinear interpolation."""

import base64
from functools import lru_cache
import threading
import zlib
import numpy as np

from studio_registry import CURVES


def parse(text):
    if len(text) > 32 * 1024 * 1024:
        raise ValueError("LUT 文件过大")
    size = None
    domain = {"DOMAIN_MIN": [0] * 3, "DOMAIN_MAX": [1] * 3}
    values = []
    for line in text.splitlines():
        fields = line.split("#")[0].split()
        if not fields or fields[0] == "TITLE":
            continue
        key = fields[0]
        if key == "LUT_3D_SIZE" and len(fields) == 2 and size is None:
            size = int(fields[1])
            if not 2 <= size <= 65:
                raise ValueError("仅支持 2–65 阶 3D LUT")
        elif key in domain and len(fields) == 4:
            domain[key] = list(map(float, fields[1:]))
        elif len(fields) == 3 and size and len(values) < size**3:
            values.append(list(map(float, fields)))
        else:
            raise ValueError("无法识别 .cube 数据")
    if not size or len(values) != size**3:
        raise ValueError("LUT 采样数量不正确")
    a = np.asarray([*domain.values(), *values], dtype="<f4")
    if not np.isfinite(a).all() or np.any(a[1] <= a[0]) or np.abs(a).max() > 1e6:
        raise ValueError("LUT 范围无效")
    return str(size) + ":" + base64.b64encode(zlib.compress(a.tobytes())).decode()


@lru_cache(32)
def table(uid, data=""):
    if uid == "look.cube":
        try:
            size, encoded = data.split(":", 1)
            n = int(size)
            if not 2 <= n <= 65 or len(encoded) > 5000000:
                raise ValueError()
            limit = (n**3 + 2) * 12
            raw = zlib.decompressobj().decompress(
                base64.b64decode(encoded, validate=True), limit + 1
            )
            a = np.frombuffer(raw, dtype="<f4").reshape(n**3 + 2, 3)
            if np.isfinite(a).all() and (a[1] > a[0]).all() and np.abs(a).max() <= 1e6:
                return a[2:].reshape(n, n, n, 3), a[0], a[1]
        except (ValueError, zlib.error, AttributeError, TypeError):
            pass
        raise ValueError("请导入有效的 3D LUT")
    dark, light, gamma, contrast, saturation = CURVES[uid]

    def rgb(s):
        return np.frombuffer(bytes.fromhex(s), np.uint8) / 255

    pixels = np.indices((33, 33, 33), dtype=np.float32)[::-1].transpose(1, 2, 3, 0) / 32
    y = (pixels @ [0.213, 0.715, 0.072])[..., None]
    graded = (
        np.clip(((pixels - y) * saturation + y - 0.5) * contrast + 0.5, 0, 1) ** gamma
    )
    return (
        (rgb(dark) + (rgb(light) - rgb(dark)) * graded).astype("f4"),
        np.zeros(3, "f"),
        np.ones(3, "f"),
    )


class Shader:
    def __init__(self):
        import moderngl

        self.gl = ctx = moderngl.create_standalone_context()
        self.program = ctx.program(
            vertex_shader="""#version 330
        void main(){
          vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
          gl_Position=vec4(p*2.-1.,0.,1.);
        }""",
            fragment_shader="""#version 330
        uniform sampler2D src;
        uniform sampler3D lut;
        uniform vec3 low,high;
        out vec4 color;
        void main(){
          vec4 px=texelFetch(src,ivec2(gl_FragCoord.xy),0);
          float n=float(textureSize(lut,0).x);
          vec3 p=clamp((px.rgb-low)/(high-low),0.,1.);
          color=vec4(texture(lut,(p*(n-1.)+.5)/n).rgb,px.a);
        }""",
        )
        self.vao = ctx.vertex_array(self.program, [])
        self.program["lut"] = 1
        self.textures = {}
        self.size = None

    def render(self, img, t, lo, hi):
        size = img.shape[1], img.shape[0]
        if self.size != size:
            if self.size:
                self.buffer.release()
                self.src.release()
            self.src = self.gl.texture(size, 3)
            self.buffer = self.gl.simple_framebuffer(size, components=3)
            self.size = size
        self.src.write(img.tobytes())
        self.src.use(0)
        if id(t) not in self.textures:
            if len(self.textures) >= 8:
                self.textures.popitem()[1][1].release()
            tex = self.gl.texture3d(t.shape[:3], 3, t.tobytes(), dtype="f4")
            tex.repeat_x = tex.repeat_y = tex.repeat_z = False
            self.textures[id(t)] = (t, tex)
        self.textures[id(t)][1].use(1)
        self.program["low"] = tuple(lo)
        self.program["high"] = tuple(hi)
        self.buffer.use()
        self.vao.render(vertices=3)
        return np.frombuffer(self.buffer.read(components=3), np.uint8).reshape(
            img.shape
        )


_local = threading.local()


def transform(img, uid, data="", gpu=True):
    t, lo, hi = table(uid, data)
    if gpu and img.size >= 200000 and not getattr(_local, "failed", False):
        try:
            if not hasattr(_local, "shader"):
                _local.shader = Shader()
            return _local.shader.render(img, t, lo, hi)
        except Exception:
            _local.failed = True
    out = np.empty_like(img)
    for y in range(0, len(img), 64):
        ix = np.clip((img[y : y + 64].astype("f") / 255 - lo) / (hi - lo), 0, 1) * (
            len(t) - 1
        )
        i = np.minimum(ix.astype(np.int32), len(t) - 2)
        f = ix - i
        value = 0
        for r in (0, 1):
            for g in (0, 1):
                for b in (0, 1):
                    weight = np.prod(
                        np.where([r, g, b], f, 1 - f), axis=2, keepdims=True
                    )
                    value += weight * t[i[:, :, 2] + b, i[:, :, 1] + g, i[:, :, 0] + r]
        out[y : y + 64] = np.clip(value * 255 + 0.5, 0, 255)
    return out

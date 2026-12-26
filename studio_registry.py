"""Original split-tone curves. Shadow/highlight RGB offsets, gamma, contrast, saturation."""

LOOKS = {
    "人像": [
        ("桃花粉", "4A172B", "FFE5D9", 0.86, 0.92, 0.79),
        ("晴窗", "123149", "FFF9EC", 0.8, 1.14, 0.94),
        ("暖砂", "43291A", "FFE4BA", 1.02, 1.12, 0.7),
        ("冷瓷", "302B44", "D9FAFF", 0.76, 0.96, 0.52),
    ],
    "风景": [
        ("苍松", "06281E", "FBFFD7", 1.08, 1.21, 1.28),
        ("大西洋", "001B48", "B2F9FF", 0.94, 1.28, 1.37),
        ("旷野", "422922", "FFE899", 1.21, 1.16, 1.45),
        ("雨林", "031811", "A4FFE4", 0.84, 1.34, 1.7),
    ],
    "电影感": [
        ("潮汐", "043542", "FFD39F", 1.09, 1.33, 0.82),
        ("午夜列车", "111831", "FFA372", 1.42, 1.19, 0.66),
        ("银幕", "16252E", "DCE5DE", 1.16, 1.46, 0.42),
        ("剧院红", "43081C", "FFECA7", 1.28, 1.24, 1.14),
    ],
    "复古胶片": [
        ("旧相馆", "493722", "FDE8B6", 0.91, 0.84, 0.4),
        ("过期彩负", "412254", "EDFFAC", 0.82, 1.23, 1.3),
        ("褪蓝", "313856", "E7E9FF", 1.18, 0.78, 0.75),
        ("红茶", "6C2319", "FFE2BA", 1.12, 1.17, 0.9),
    ],
    "黑白": [
        ("石墨", "030303", "FFFFFF", 1.02, 1.64, 0),
        ("银盐", "222222", "F5F5F5", 0.69, 1.08, 0),
        ("蓝晒", "04112D", "C8FBFF", 1.2, 1.17, 0),
        ("铂印", "3B231B", "FFF4DD", 1.33, 0.95, 0),
    ],
    "日系": [
        ("薄荷汽水", "205052", "E1FFF8", 0.72, 0.83, 0.93),
        ("樱饼", "593247", "FFF0FB", 0.66, 0.97, 0.73),
        ("白昼", "313D49", "F5FFFF", 0.63, 1.17, 0.44),
        ("海街", "16335A", "FFFACA", 0.87, 1.05, 1.36),
    ],
    "夜景": [
        ("霓虹街", "24003D", "69E8FF", 1.38, 1.46, 1.84),
        ("灯火", "0A1224", "FFB455", 1.68, 1.22, 1.32),
        ("月蚀", "171024", "AAA1FF", 1.47, 1.01, 0.62),
        ("深海", "001929", "54FCD5", 1.62, 1.34, 0.8),
    ],
    "冷色调": [
        ("冰川", "002E4A", "CAEAFF", 0.74, 1.15, 0.76),
        ("紫晶", "34104D", "C9C2FF", 0.93, 1.1, 1.24),
        ("蓝钢", "0B1E38", "ACC8EF", 1.09, 1.46, 0.32),
        ("极地", "003E51", "AAF4F6", 1.18, 0.9, 1.28),
    ],
    "暖色调": [
        ("焦糖", "481907", "FFC88C", 1.32, 1.04, 0.83),
        ("蜂蜜", "4B2F09", "FFF7AD", 0.74, 1.08, 0.86),
        ("夕烧", "621633", "FFBA73", 1.06, 1.3, 1.3),
        ("琥珀", "37160C", "FFD453", 1.14, 1.37, 0.46),
    ],
    "美食": [
        ("番茄", "250A10", "FFDAD0", 0.84, 1.29, 1.8),
        ("青柠", "183909", "F5FFC1", 0.79, 1.1, 1.58),
        ("莓果", "3F013C", "FFE0FF", 0.94, 1.26, 1.56),
        ("奶油", "463629", "FFFAE0", 0.66, 0.95, 1.11),
    ],
    "科幻": [
        ("等离子", "390043", "00FFFF", 0.81, 1.65, 1.62),
        ("终端", "001505", "75FF90", 1.04, 1.53, 0.07),
        ("磁暴", "080070", "FF5298", 0.92, 1.62, 1.02),
        ("辐射", "4D006D", "DAFF09", 1.13, 1.6, 0.27),
    ],
    "基础调色": [
        ("提亮", "000000", "FFFFFF", 0.58, 1, 1),
        ("压暗", "000000", "FFFFFF", 1.67, 1, 1),
        ("高反差", "000000", "FFFFFF", 1, 1.65, 1),
        ("低饱和", "000000", "FFFFFF", 1, 1, 0.31),
    ],
}
CURVES = {}
GROUPS = {
    "光效": "glow:辉光 bloom:泛光 flare:镜头光晕 flash:曝光闪白 neon:边缘发光 dispersion:色散",
    "动态": "shake:镜头震动 zoom:缓慢缩放 radial:径向模糊 motion:运动模糊 ripple:冲击波",
    "风格化": "rgb:RGB分离 glitch:故障艺术 scan:扫描线 crt:CRT pixel:像素化 halftone:半色调 mosaic:马赛克 invert:色彩反相 emboss:浮雕 sketch:素描 grain:胶片颗粒",
    "空间与画面": "mirror:镜像 kaleido:万花筒 twist:画面扭曲 fisheye:鱼眼 split:分屏 vignette:暗角 edgeblur:边缘模糊",
    "氛围与粒子": "snow:雪花 rain:雨滴 stars:星光 dust:灰尘 bokeh:光斑 float:漂浮粒子",
}


def registry(Effect, Parameter):
    intensity = Parameter("mix", "强度", 0, 100, 100, "%")
    amount = Parameter("amount", "幅度", 1, 100, 48, "%")
    for group, looks in LOOKS.items():
        for name, *curve in looks:
            uid = "look." + curve[0].lower() + "." + name
            CURVES[uid] = curve
            yield Effect(uid, name, "", group, name, (intensity,))
    from creative import LOOKS as classic

    for code, (name, _) in classic.items():
        yield Effect(
            "look.classic." + code,
            name + " · 经典"
            if any(name == v[0] for group in LOOKS.values() for v in group)
            else name,
            "",
            "经典滤镜",
            code,
            (intensity,),
        )
    yield Effect("look.cube", "自定义 LUT", "", "自定义滤镜", "cube", (intensity,))
    for group, items in GROUPS.items():
        for pair in items.split():
            uid, name = pair.split(":")
            yield Effect(
                "studio." + uid,
                name,
                "",
                group,
                uid,
                (intensity,)
                if uid in ("invert", "mirror", "emboss", "sketch")
                else (intensity, amount),
            )

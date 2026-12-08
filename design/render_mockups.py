# -*- coding: utf-8 -*-
"""把三张界面设计稿用 Pillow 按 2x 超采样绘制成 PNG。"""
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from pathlib import Path

S = 2  # 超采样倍数
FD = Path(r"C:\Windows\Fonts")
OUT = Path(r"E:\ai工作区\新建文件夹\design")


def ft(size, w="r", mono=False):
    if mono:
        path = FD / ("consolab.ttf" if w == "b" else "consola.ttf")
    else:
        path = FD / {"r": "msyh.ttc", "b": "msyhbd.ttc", "l": "msyhl.ttc"}[w]
    return ImageFont.truetype(str(path), int(round(size * S)))


def P(v):
    return int(round(v * S))


def tw(s, f):
    return f.getlength(s) / S


def radial(w, h, c0, c1, cx, cy, r):
    """逻辑分辨率上算渐变，再放大到 2x，省内存。"""
    W, H = int(round(w)), int(round(h))
    yy, xx = np.mgrid[0:H, 0:W]
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / r
    t = np.clip(d, 0, 1)[..., None]
    arr = np.array(c0, float) * (1 - t) + np.array(c1, float) * t
    im = Image.fromarray(arr.astype(np.uint8), "RGB").convert("RGBA")
    return im.resize((W * S, H * S), Image.BICUBIC)


def vgrad(w, h, c0, c1):
    W, H = int(round(w)), int(round(h))
    t = np.linspace(0, 1, H)[:, None]
    arr = np.array(c0, float) * (1 - t) + np.array(c1, float) * t
    arr = np.repeat(arr[:, None, :], W, axis=1).astype(np.uint8)
    im = Image.fromarray(arr, "RGB").convert("RGBA")
    return im.resize((W * S, H * S), Image.BICUBIC)


def rr(d, box, r, fill=None, outline=None, width=1):
    x0, y0, x1, y1 = [P(v) for v in box]
    d.rounded_rectangle([x0, y0, x1, y1], radius=P(r), fill=fill,
                        outline=outline, width=P(width) if outline else 0)


def txt(d, x, y, s, f, fill, anchor="la"):
    d.text((P(x), P(y)), s, font=f, fill=fill, anchor=anchor)


def shadow(page, box, radius, blur, color, oy=0):
    layer = Image.new("RGBA", page.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    x0, y0, x1, y1 = [P(v) for v in box]
    d.rounded_rectangle([x0, P(box[1] + oy), x1, P(box[3] + oy)],
                        radius=P(radius), fill=color)
    layer = layer.filter(ImageFilter.GaussianBlur(P(blur)))
    page.alpha_composite(layer)


def mask_round(win, r):
    m = Image.new("L", win.size, 0)
    ImageDraw.Draw(m).rounded_rectangle(
        [0, 0, win.width - 1, win.height - 1], radius=P(r), fill=255)
    win.putalpha(m)


def charwrap(chars, f, maxw):
    lines, cur, cw = [], [], 0.0
    for ch, mk in chars:
        w = f.getlength(ch) / S
        if cur and cw + w > maxw:
            lines.append(cur)
            cur, cw = [], 0.0
        cur.append((ch, mk))
        cw += w
    if cur:
        lines.append(cur)
    return lines


def draw_rich_line(d, x, y, chars, f, color, mark_color, mark_bg):
    cx, i = x, 0
    while i < len(chars):
        j, mk = i, chars[i][1]
        while j < len(chars) and chars[j][1] == mk:
            j += 1
        s = "".join(c for c, _ in chars[i:j])
        w = f.getlength(s) / S
        if mk:
            rr(d, (cx - 1, y - 2, cx + w + 1, y + 15), 3, fill=mark_bg)
        txt(d, cx, y, s, f, mark_color if mk else color)
        cx += w
        i = j


def draw_rich(d, x, y, segs, f, maxw, maxlines, lineh, color, mark_color, mark_bg):
    chars = [(ch, mk) for t, mk in segs for ch in t]
    lines = charwrap(chars, f, maxw)
    if len(lines) > maxlines:
        lines = lines[:maxlines]
        last = lines[-1]
        while last and sum(f.getlength(c) for c, _ in last) / S + tw("…", f) > maxw:
            last.pop()
        last.append(("…", False))
    for i, ln in enumerate(lines):
        draw_rich_line(d, x, y + i * lineh, ln, f, color, mark_color, mark_bg)


def draw_mixed(d, x, y, s, f_mono, f_cjk, fill):
    cx = x
    for ch in s:
        f = f_cjk if ord(ch) >= 0x2E80 else f_mono
        d.text((P(cx), P(y)), ch, font=f, fill=fill, anchor="ls")
        cx += f.getlength(ch) / S
    return cx


def mixed_width(s, f_mono, f_cjk):
    return sum((f_cjk if ord(ch) >= 0x2E80 else f_mono).getlength(ch) for ch in s) / S


def draw_mixed_fit(d, x, y, s, f_mono, f_cjk, fill, maxw):
    if mixed_width(s, f_mono, f_cjk) > maxw:
        while s and mixed_width(s + "…", f_mono, f_cjk) > maxw:
            s = s[:-1]
        s = s + "…"
    return draw_mixed(d, x, y, s, f_mono, f_cjk, fill)


def tint_h(img, box, color, a0, a1):
    x0, y0, x1, y1 = box
    W, H = int(round(x1 - x0)), int(round(y1 - y0))
    t = np.linspace(0, 1, W)
    a = ((a0 * (1 - t) + a1 * t) * 255).astype(np.uint8)
    arr = np.zeros((H, W, 4), np.uint8)
    arr[..., :3] = color
    arr[..., 3] = np.repeat(a[None, :], H, axis=0)
    layer = Image.fromarray(arr, "RGBA")
    img.alpha_composite(layer, (P(x0), P(y0)))


# ---------------------------------------------------------------- mockup A
A_ACCENT = (94, 234, 212)

ROWS_A = [
    dict(tile="PY", tb=(30, 60, 60), tf=(127, 240, 218), title="make_card.py", tag="Python",
         path=r"E:\ai工作区\剪切历史板\share",
         segs=[("生成 1080×1440 分享卡片；", 0), ("二维码", 1), ("按模块整数倍渲染，保证", 0),
               ("静区", 1), (" ≥ 4 模块，链接读取前先 lstrip 去掉 BOM。", 0)], score="0.93", sel=True),
    dict(tile="TXT", tb=(44, 50, 60), tf=(185, 194, 208), title="当前链接.txt", tag="纯文本",
         path=r"E:\ai工作区\剪切历史板\share",
         segs=[("https://gofile.io/d/Zif4M5xn · 无 BOM 写入，读取时 lstrip，避免二维码内容被污染。", 0)],
         score="0.87", sel=False),
    dict(tile="MD", tb=(44, 50, 60), tf=(195, 202, 213), title="二维码踩坑.md", tag="Markdown",
         path=r"E:\ai工作区\剪切历史板\notes",
         segs=[("BOM 会被编进", 0), ("二维码", 1), ("导致扫不出；Set-Content 需用 UTF8NoBOM，脚本里再兜底处理。", 0)],
         score="0.84", sel=False),
    dict(tile="PY", tb=(30, 60, 60), tf=(127, 240, 218), title="qr_upload.py", tag="Python",
         path=r"E:\ai工作区\剪切历史板\tools",
         segs=[("上传构建产物到 gofile，回写当前链接.txt；失败时保留旧链接并重试。", 0)],
         score="0.72", sel=False),
    dict(tile="PNG", tb=(58, 48, 30), tf=(242, 192, 120), title="二维码.png", tag="图像",
         path=r"E:\ai工作区\剪切历史板\share",
         segs=[("1080×1080 · 12-06 22:41 更新 · 分享卡片用图。", 0)],
         score="0.66", sel=False),
]


def render_a():
    page = radial(900, 680, (35, 44, 59), (7, 9, 13), 225, 54, 1050)
    W, H, X, Y = 768, 609, 66, 35
    shadow(page, (X, Y, X + W, Y + H), 20, 34, (0, 0, 0, 195), oy=18)

    win = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    win.alpha_composite(vgrad(W, H, (24, 28, 36), (15, 18, 24)))
    d = ImageDraw.Draw(win)

    # header
    d.ellipse([P(22), P(27), P(38), P(43)], outline=(109, 118, 134), width=P(2))
    d.line([P(36), P(41), P(43), P(48)], fill=(109, 118, 134), width=P(2))
    fq = ft(18)
    txt(d, 52, 36, "二维码 静区 脚本", fq, (242, 245, 248), anchor="ls")
    qw = tw("二维码 静区 脚本", fq)
    rr(d, (52 + qw + 3, 26, 52 + qw + 5, 46), 1, fill=A_ACCENT)

    fmeta = ft(12)
    meta = "本地索引 · 12,847 个文件"
    mw = tw(meta, fmeta)
    d.ellipse([P(746 - mw - 16), P(32), P(746 - mw - 10), P(38)], fill=A_ACCENT)
    txt(d, 746, 35, meta, fmeta, (139, 148, 163), anchor="rm")
    d.line([P(0), P(70), P(W), P(70)], fill=(37, 43, 52), width=P(1))

    # rows
    fti, fpa, fsn = ft(14.5, "b"), ft(11.5), ft(12.5)
    ftag, fsc, ftile = ft(11), ft(12, "b", mono=True), ft(10.5, "b", mono=True)
    y = 78
    for row in ROWS_A:
        if row["sel"]:
            tint_h(win, (0, y, W, y + 95), A_ACCENT, 0.10, 0.01)
            rr(d, (0, y + 8, 3.5, y + 87), 2, fill=A_ACCENT)
        rr(d, (22, y + 12, 56, y + 46), 9, fill=row["tb"])
        txt(d, 39, y + 30, row["tile"], ftile, row["tf"], anchor="mm")
        txt(d, 70, y + 27, row["title"], fti, (242, 245, 248), anchor="ls")
        txt(d, 70 + tw(row["title"], fti) + 8, y + 27, row["tag"], ftag, (125, 135, 151), anchor="ls")
        txt(d, 70, y + 46, row["path"], fpa, (125, 135, 151), anchor="ls")
        draw_rich(d, 70, y + 52, row["segs"], fsn, 616, 2, 18,
                  (164, 173, 187), (191, 247, 236), (30, 58, 60))
        txt(d, 746, y + 26, row["score"], fsc, A_ACCENT if row["sel"] else (95, 104, 120), anchor="rm")
        y += 95

    # footer
    d.line([P(0), P(H - 46), P(W), P(H - 46)], fill=(37, 43, 52), width=P(1))
    fk, fl = ft(10.5, mono=True), ft(11.5)
    cy = H - 23
    x = 20
    toks = [("k", "↑"), ("k", "↓"), ("l", "选择"), ("k", "↵"), ("l", "打开"),
            ("k", "Tab"), ("l", "预览"), ("k", "Esc"), ("l", "关闭")]
    for kind, label in toks:
        if kind == "k":
            w = tw(label, fk) + 10
            rr(d, (x, cy - 10, x + w, cy + 10), 5, fill=(38, 43, 51),
               outline=(52, 58, 68), width=1)
            txt(d, x + w / 2, cy + 1, label, fk, (195, 202, 213), anchor="mm")
            x += w + 6
        else:
            txt(d, x, cy, label, fl, (125, 135, 151), anchor="lm")
            x += tw(label, fl) + 14
    txt(d, 748, cy, "Ctrl Shift Space 全局唤起 · 完全离线", ft(11), (95, 104, 120), anchor="rm")

    mask_round(win, 20)
    page.alpha_composite(win, (P(X), P(Y)))
    rr(ImageDraw.Draw(page), (X, Y, X + W - 0.5, Y + H - 0.5), 20,
       outline=(42, 48, 58), width=1)
    page.convert("RGB").save(OUT / "shot-a.png")
    print("saved shot-a.png")


# ---------------------------------------------------------------- mockup B
def icon_search(d, cx, cy, c, w=1.8):
    r = 5.5
    d.ellipse([P(cx - r), P(cy - r), P(cx + r), P(cy + r)], outline=c, width=P(w))
    d.line([P(cx + 4), P(cy + 4), P(cx + 8), P(cy + 8)], fill=c, width=P(w))


def icon_clock(d, cx, cy, c):
    d.ellipse([P(cx - 6), P(cy - 6), P(cx + 6), P(cy + 6)], outline=c, width=P(1.6))
    d.line([P(cx), P(cy - 3.5), P(cx), P(cy + 1)], fill=c, width=P(1.6))
    d.line([P(cx), P(cy + 1), P(cx + 3), P(cy + 3)], fill=c, width=P(1.6))


def icon_star(d, cx, cy, c):
    import math
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        r = 6 if i % 2 == 0 else 2.6
        pts.append((P(cx + r * math.cos(ang)), P(cy + r * math.sin(ang))))
    d.polygon(pts, outline=c, width=P(1.5))


def icon_folder(d, cx, cy, c):
    d.line([P(cx - 6), P(cy + 3), P(cx - 6), P(cy - 3.5), P(cx - 2), P(cy - 3.5),
            P(cx - 1), P(cy - 2), P(cx + 6), P(cy - 2), P(cx + 6), P(cy + 3)], fill=c, width=P(1.6))
    d.line([P(cx - 6), P(cy + 3), P(cx + 6), P(cy + 3)], fill=c, width=P(1.6))


def icon_doc(d, cx, cy, c):
    d.line([P(cx - 4.5), P(cy - 6), P(cx + 2), P(cy - 6), P(cx + 4.5), P(cy - 3.5),
            P(cx + 4.5), P(cy + 6), P(cx - 4.5), P(cy + 6), P(cx - 4.5), P(cy - 6)], fill=c, width=P(1.4))
    for yy in (cy - 2, cy + 0.5, cy + 3):
        d.line([P(cx - 2.5), P(yy), P(cx + 2.5), P(yy)], fill=c, width=P(1.2))


def icon_code(d, cx, cy, c):
    d.line([P(cx - 3.5), P(cy - 2.5), P(cx - 6.5), P(cy), P(cx - 3.5), P(cy + 2.5)], fill=c, width=P(1.5))
    d.line([P(cx + 3.5), P(cy - 2.5), P(cx + 6.5), P(cy), P(cx + 3.5), P(cy + 2.5)], fill=c, width=P(1.5))


def icon_img(d, cx, cy, c):
    d.rounded_rectangle([P(cx - 6), P(cy - 4.5), P(cx + 6), P(cy + 4.5)], radius=P(1.5), outline=c, width=P(1.4))
    d.ellipse([P(cx - 3.5), P(cy - 2.5), P(cx - 1.5), P(cy - 0.5)], fill=c)
    d.line([P(cx - 4), P(cy + 3), P(cx - 1), P(cy), P(cx + 1.5), P(cy + 2), P(cx + 4), P(cy + 3)], fill=c, width=P(1.2))


ROWS_B = [
    dict(tile="PY", tb=(221, 242, 234), tf=(12, 107, 88), title="make_card.py", tag="Python",
         path=r"E:\ai工作区\剪切历史板\share\make_card.py",
         segs=[("生成分享卡片；", 0), ("二维码", 1), ("按模块整数倍渲染保证静区 ≥ 4 模块，链接读取前 lstrip 去 ", 0), ("BOM", 1), ("…", 0)],
         score="0.93", sel=True),
    dict(tile="TXT", tb=(236, 234, 222), tf=(116, 114, 92), title="当前链接.txt", tag="纯文本",
         path=r"E:\ai工作区\剪切历史板\share\当前链接.txt",
         segs=[("https://gofile.io/d/Zif4M5xn · 无 BOM 写入，避免二维码内容被污染", 0)],
         score="0.86", sel=False),
    dict(tile="MD", tb=(240, 231, 218), tf=(138, 97, 53), title="二维码踩坑.md", tag="Markdown",
         path=r"E:\ai工作区\剪切历史板\notes\二维码踩坑.md",
         segs=[("BOM 会被编进", 0), ("二维码", 1), ("导致扫不出；Set-Content 需 UTF8NoBOM，脚本里再兜底", 0)],
         score="0.82", sel=False),
    dict(tile="PY", tb=(221, 242, 234), tf=(12, 107, 88), title="qr_upload.py", tag="Python",
         path=r"E:\ai工作区\剪切历史板\tools\qr_upload.py",
         segs=[("上传构建产物到 gofile，回写当前链接.txt；失败时保留旧链接", 0)],
         score="0.74", sel=False),
    dict(tile="SLN", tb=(236, 234, 222), tf=(116, 114, 92), title="剪切历史板.sln", tag="解决方案",
         path=r"E:\ai工作区\剪切历史板\剪切历史板.sln",
         segs=[("解决方案文件 · 12 个项目引用 · 最近构建 12-06 22:41", 0)],
         score="0.61", sel=False),
]


def render_b():
    page = radial(1380, 900, (249, 248, 243), (214, 210, 197), 200, -30, 1500)
    W, H, X, Y = 1280, 800, 50, 50
    shadow(page, (X, Y, X + W, Y + H), 16, 50, (90, 75, 40, 75), oy=26)

    win = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    rr(ImageDraw.Draw(win), (0, 0, W, H), 16, fill=(251, 250, 246))
    d = ImageDraw.Draw(win)
    INK, SUB, FAINT, LINE = (26, 27, 30), (111, 114, 119), (154, 156, 159), (231, 228, 218)
    ACC = (14, 124, 102)

    # titlebar
    rr(d, (16, 11, 34, 29), 5, fill=(20, 149, 123))
    txt(d, 25, 21, "索", ft(10, "b"), (255, 255, 255), anchor="mm")
    txt(d, 42, 21, "索引本", ft(12.5, "b"), INK, anchor="lm")
    txt(d, 42 + tw("索引本", ft(12.5, "b")) + 8, 21, "本地文件语义搜索", ft(11), FAINT, anchor="lm")
    for i, kind in enumerate(("min", "max", "close")):
        cx = 1174 + i * 36
        cy = 20
        if kind == "min":
            d.line([P(cx - 5), P(cy), P(cx + 5), P(cy)], fill=(119, 120, 111), width=P(1.2))
        elif kind == "max":
            d.rectangle([P(cx - 5), P(cy - 5), P(cx + 5), P(cy + 5)], outline=(119, 120, 111), width=P(1.1))
        else:
            d.line([P(cx - 5), P(cy - 5), P(cx + 5), P(cy + 5)], fill=(119, 120, 111), width=P(1.2))
            d.line([P(cx + 5), P(cy - 5), P(cx - 5), P(cy + 5)], fill=(119, 120, 111), width=P(1.2))
    d.line([P(0), P(40), P(W), P(40)], fill=LINE, width=P(1))

    # sidebar
    d.rectangle([P(0), P(40), P(236), P(H)], fill=(245, 244, 239))
    d.line([P(236), P(40), P(236), P(H)], fill=LINE, width=P(1))
    fnav = ft(12.5)
    navs = [("search", "搜索", True), ("clock", "最近", False), ("star", "收藏", False)]
    ny = 54
    for kind, label, on in navs:
        if on:
            rr(d, (12, ny, 224, ny + 34), 8, fill=(223, 243, 236))
        col = (10, 95, 77) if on else (139, 141, 134)
        icon = {"search": icon_search, "clock": icon_clock, "star": icon_star}[kind]
        icon(d, 30, ny + 17, col)
        txt(d, 44, ny + 17, label, ft(12.5, "b" if on else "r"),
            (10, 95, 77) if on else SUB, anchor="lm")
        ny += 34

    txt(d, 22, 156, "类型", ft(10.5), FAINT, anchor="lm")
    ft_cnt = ft(10.5, mono=True)
    items = [("folder", "全部文件", "96.4k"), ("doc", "文档", "41.2k"),
             ("code", "代码", "18.7k"), ("img", "图片", "8.3k")]
    iy = 172
    for kind, name, cnt in items:
        icon = {"folder": icon_folder, "doc": icon_doc, "code": icon_code, "img": icon_img}[kind]
        icon(d, 26, iy + 14, (139, 141, 134))
        txt(d, 44, iy + 14, name, ft(12), (82, 84, 90), anchor="lm")
        txt(d, 214, iy + 14, cnt, ft_cnt, FAINT, anchor="rm")
        iy += 28

    txt(d, 22, 292, "目录", ft(10.5), FAINT, anchor="lm")
    dirs = [("E:\\ai工作区", "8.2k"), ("E:\\文档", "41.3k"), ("D:\\下载", "2.1k")]
    dy = 306
    for name, cnt in dirs:
        icon_folder(d, 26, dy + 14, (139, 141, 134))
        txt(d, 44, dy + 14, name, ft(12), (82, 84, 90), anchor="lm")
        txt(d, 214, dy + 14, cnt, ft_cnt, FAINT, anchor="rm")
        dy += 28

    txt(d, 22, 420, "最近索引", ft(10.5), FAINT, anchor="lm")
    recent = [("make_card.py", "2 分钟前"), ("二维码踩坑.md", "昨天"), ("当前链接.txt", "12-06")]
    ry = 436
    for name, when in recent:
        icon_doc(d, 26, ry + 14, (139, 141, 134))
        txt(d, 44, ry + 14, name, ft(11.5), (82, 84, 90), anchor="lm")
        txt(d, 214, ry + 14, when, ft(9.5), FAINT, anchor="rm")
        ry += 28

    rr(d, (12, 726, 224, 786), 10, fill=(255, 255, 255), outline=LINE, width=1)
    txt(d, 24, 738, "128,430 段已索引", ft(13, "b"), INK, anchor="lm")
    txt(d, 24, 760, "约 412 MB · 2 分钟前更新", ft(10.5), FAINT, anchor="lm")

    # main head
    rr(d, (256, 56, 1260, 100), 10, fill=(255, 255, 255), outline=LINE, width=1)
    icon_search(d, 272, 78, (139, 141, 134), 1.7)
    fq = ft(14.5)
    txt(d, 292, 79, "改 BOM 的二维码脚本", fq, (43, 44, 47), anchor="lm")
    qw = tw("改 BOM 的二维码脚本", fq)
    d.rectangle([P(292 + qw + 2), P(69), P(292 + qw + 4), P(88)], fill=ACC)
    kx, kw = 1248 - (tw("Ctrl K", ft(10.5, mono=True)) + 12), tw("Ctrl K", ft(10.5, mono=True)) + 12
    rr(d, (kx, 68, kx + kw, 88), 5, fill=(244, 243, 238), outline=LINE, width=1)
    txt(d, kx + kw / 2, 79, "Ctrl K", ft(10.5, mono=True), (139, 141, 134), anchor="mm")

    chips = [("全部", True), ("代码", False), ("文档", False), ("图片", False), ("近 30 天", False)]
    cx = 256
    fch = ft(11.5)
    for label, on in chips:
        w = tw(label, fch) + 22
        rr(d, (cx, 112, cx + w, 138), 13, fill=ACC if on else (255, 255, 255),
           outline=None if on else LINE, width=1)
        txt(d, cx + w / 2, 126, label, fch, (255, 255, 255) if on else SUB, anchor="mm")
        cx += w + 8

    d.line([P(0), P(148), P(W), P(148)], fill=LINE, width=P(1))
    d.line([P(880), P(148), P(880), P(H)], fill=LINE, width=P(1))

    # results
    fti, ftag, fpa, fsn = ft(13.5, "b"), ft(10.5), ft(11), ft(12)
    fsc, ftile = ft(11.5, mono=True), ft(10, "b", mono=True)
    y = 154
    for row in ROWS_B:
        if row["sel"]:
            d.rectangle([P(236), P(y), P(880), P(y + 97)], fill=(237, 247, 241))
            rr(d, (236, y + 10, 239, y + 87), 2, fill=ACC)
        rr(d, (256, y + 11, 288, y + 43), 8, fill=row["tb"])
        txt(d, 272, y + 28, row["tile"], ftile, row["tf"], anchor="mm")
        txt(d, 300, y + 28, row["title"], fti, INK, anchor="ls")
        txt(d, 300 + tw(row["title"], fti) + 8, y + 28, row["tag"], ftag, FAINT, anchor="ls")
        txt(d, 300, y + 47, row["path"], fpa, FAINT, anchor="ls")
        draw_rich(d, 300, y + 52, row["segs"], fsn, 540, 2, 17,
                  (102, 106, 99), (7, 94, 75), (201, 236, 223))
        txt(d, 860, y + 27, row["score"], fsc, ACC if row["sel"] else (163, 165, 156), anchor="rm")
        y += 97

    # preview
    fpt = ft(13, "b")
    txt(d, 896, 172, "make_card.py", fpt, INK, anchor="ls")
    txt(d, 896 + tw("make_card.py", fpt) + 8, 172, "Python", ft(10.5), FAINT, anchor="ls")
    txt(d, 896, 190, r"E:\ai工作区\剪切历史板\share\make_card.py", ft(10.5), FAINT, anchor="ls")
    rr(d, (896, 202, 948, 230), 7, fill=ACC)
    txt(d, 922, 216, "打开", ft(11.5), (255, 255, 255), anchor="mm")
    rr(d, (956, 202, 1072, 230), 7, fill=(255, 255, 255), outline=LINE, width=1)
    txt(d, 1014, 216, "打开所在文件夹", ft(11.5), (74, 76, 80), anchor="mm")

    rr(d, (896, 242, 1264, 422), 10, fill=(244, 242, 236), outline=LINE, width=1)
    code = [
        "import qrcode",
        "from pathlib import Path",
        'LINK = Path("当前链接.txt")',
        'link = LINK.read_text().lstrip("\\ufeff")  # 去BOM',
        "qr = qrcode.QRCode(border=4)  # 静区 ≥ 4 模块",
        "qr.add_data(link)",
        'img = qr.make_image()',
        'img.save("二维码.png")',
    ]
    fcm, fcc, fcn = ft(11.5, "r", mono=True), ft(11.5), ft(10.5, "r", mono=True)
    for i, line in enumerate(code):
        ly = 252 + i * 20
        if i in (3, 4):
            d.rectangle([P(897), P(ly - 2), P(1263), P(ly + 16)], fill=(227, 243, 236))
            d.rectangle([P(897), P(ly - 2), P(899), P(ly + 16)], fill=ACC)
        txt(d, 926, ly + 12, str(i + 1), fcn, (180, 177, 166), anchor="rs")
        draw_mixed_fit(d, 936, ly + 12, line, fcm, fcc, (75, 77, 71), 316)

    meta = [("大小", "12.4 KB"), ("修改时间", "12-06 22:41"),
            ("匹配", "4 处 · 相似度 0.93"), ("类型", "Python 源码")]
    for i, (k, v) in enumerate(meta):
        mx = 896 if i % 2 == 0 else 1080
        my = 440 if i < 2 else 474
        txt(d, mx, my, k, ft(10.5), FAINT, anchor="lm")
        txt(d, mx, my + 16, v, ft(12), (60, 62, 66), anchor="lm")

    # 匹配片段
    fmh, fms, fsm = ft(9.5, mono=True), ft(11, mono=True), ft(11)
    txt(d, 896, 522, "匹配片段", ft(10.5), FAINT, anchor="la")
    matches = [("第 4 行", 'link = LINK.read_text().lstrip("\\ufeff")'),
               ("第 5 行", 'qr = qrcode.QRCode(border=4)'),
               ("第 1 行", 'import qrcode'),
               ("第 7 行", 'img.save("二维码.png")')]
    for i, (ln, snippet) in enumerate(matches):
        my = 538 + i * 38
        rr(d, (896, my + 2, 898, my + 24), 1, fill=ACC)
        txt(d, 908, my + 12, ln, fmh, (163, 165, 156), anchor="la")
        draw_mixed_fit(d, 908, my + 26, snippet, fsm, fcc, (75, 77, 71), 340)

    d.line([P(880), P(760), P(W), P(760)], fill=LINE, width=P(1))
    d.rounded_rectangle([P(896), P(772), P(912), P(790)], radius=P(2), outline=ACC, width=P(1.5))
    d.line([P(900), P(772), P(900), P(778)], fill=ACC, width=P(1.5))
    txt(d, 920, 781, "已建立索引 · 内容来自本地文件，未上传", ft(10.5), FAINT, anchor="lm")

    mask_round(win, 16)
    page.alpha_composite(win, (P(X), P(Y)))
    rr(ImageDraw.Draw(page), (X, Y, X + W - 0.5, Y + H - 0.5), 16, outline=(217, 213, 202), width=1)
    page.convert("RGB").save(OUT / "shot-b.png")
    print("saved shot-b.png")


# ---------------------------------------------------------------- mockup C
def render_c():
    page = radial(1040, 780, (249, 248, 243), (214, 210, 197), 160, -30, 1100)
    W, H, X, Y = 940, 550, 50, 115
    shadow(page, (X, Y, X + W, Y + H), 16, 40, (90, 75, 40, 70), oy=22)

    win = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    rr(ImageDraw.Draw(win), (0, 0, W, H), 16, fill=(251, 250, 246))
    d = ImageDraw.Draw(win)
    INK, SUB, FAINT, LINE = (26, 27, 30), (111, 114, 119), (154, 156, 159), (231, 228, 218)
    ACC = (14, 124, 102)

    # titlebar
    rr(d, (16, 11, 34, 29), 5, fill=(20, 149, 123))
    txt(d, 25, 21, "索", ft(10, "b"), (255, 255, 255), anchor="mm")
    txt(d, 42, 21, "索引本", ft(12.5, "b"), INK, anchor="lm")
    namew = tw("索引本", ft(12.5, "b"))
    pw = tw("首次设置", ft(10.5)) + 16
    rr(d, (42 + namew + 10, 12, 42 + namew + 10 + pw, 30), 9, fill=(242, 240, 233))
    txt(d, 42 + namew + 10 + pw / 2, 21, "首次设置", ft(10.5), SUB, anchor="mm")
    for i, kind in enumerate(("min", "max", "close")):
        cx, cy = 850 + i * 30, 20
        if kind == "min":
            d.line([P(cx - 4), P(cy), P(cx + 4), P(cy)], fill=(119, 120, 111), width=P(1.2))
        elif kind == "max":
            d.rectangle([P(cx - 4), P(cy - 4), P(cx + 4), P(cy + 4)], outline=(119, 120, 111), width=P(1.1))
        else:
            d.line([P(cx - 4), P(cy - 4), P(cx + 4), P(cy + 4)], fill=(119, 120, 111), width=P(1.2))
            d.line([P(cx + 4), P(cy - 4), P(cx - 4), P(cy + 4)], fill=(119, 120, 111), width=P(1.2))
    d.line([P(0), P(40), P(W), P(40)], fill=LINE, width=P(1))

    txt(d, 26, 62, "建立本地索引", ft(20, "b"), INK, anchor="la")
    txt(d, 26, 92, "选好文件夹，泡杯茶的功夫，以后用嘴找文件。", ft(12.5), SUB, anchor="la")

    def step_num(cy, n):
        d.ellipse([P(26), P(cy - 12), P(50), P(cy + 12)], outline=(216, 212, 200), width=P(1.2))
        txt(d, 38, cy + 1, n, ft(10.5, "b", mono=True), ACC, anchor="mm")

    # 01
    step_num(134, "01")
    txt(d, 68, 126, "索引这些文件夹", ft(13, "b"), INK, anchor="la")
    txt(d, 68, 146, "可按需增删，之后随时能改", ft(11), FAINT, anchor="la")

    def folder_chip(x, y, name, cnt, add=False):
        fn, fc = ft(12), ft(10.5, mono=True)
        if add:
            w = tw("+ 添加文件夹", fn) + 22
            rr(d, (x, y, x + w, y + 32), 8, outline=(14, 124, 102), width=1)
            txt(d, x + 11, y + 16, "+ 添加文件夹", fn, ACC, anchor="lm")
            return w
        w = 10 + 13 + 6 + tw(name, fn) + 6 + tw(cnt, fc) + 8 + 10 + 10
        rr(d, (x, y, x + w, y + 32), 8, fill=(255, 255, 255), outline=LINE, width=1)
        icon_folder(d, x + 16, y + 16, (139, 141, 134))
        txt(d, x + 29, y + 16, name, fn, (63, 65, 69), anchor="lm")
        txt(d, x + 29 + tw(name, fn) + 6, y + 16, cnt, fc, FAINT, anchor="lm")
        txt(d, x + w - 12, y + 16, "×", ft(12), (179, 180, 171), anchor="mm")
        return w

    x = 68
    for name, cnt in ((r"E:\ai工作区", "8.2k"), (r"E:\文档", "41.3k"), (r"D:\下载", "2.1k")):
        x += folder_chip(x, 162, name, cnt) + 8
    folder_chip(x, 162, "", "", add=True)

    # 02
    step_num(222, "02")
    txt(d, 68, 214, "索引内容", ft(13, "b"), INK, anchor="la")
    txt(d, 68, 234, "越往后越准，也越慢；可以先用中间档跑起来", ft(11), FAINT, anchor="la")

    opts = [("仅文件名", "只记路径和名称，几秒建完。适合先试试手感。", False),
            ("文本与文档", "代码、Office、PDF 抽正文后建索引，搜“意思”。", True),
            ("含扫描件", "额外对图片做 OCR，能搜图里的字，耗时更长。", False)]
    cardw = 275
    for i, (title, desc, on) in enumerate(opts):
        cx = 68 + i * (cardw + 10)
        cy = 252
        if on:
            rr(d, (cx, cy, cx + cardw, cy + 84), 11, fill=(242, 250, 246),
               outline=(14, 124, 102), width=2)
        else:
            rr(d, (cx, cy, cx + cardw, cy + 84), 11, fill=(255, 255, 255), outline=LINE, width=1)
        # radio
        rcx, rcy = cx + 20, cy + 19
        if on:
            d.ellipse([P(rcx - 6.5), P(rcy - 6.5), P(rcx + 6.5), P(rcy + 6.5)], outline=ACC, width=P(1.6))
            d.ellipse([P(rcx - 3), P(rcy - 3), P(rcx + 3), P(rcy + 3)], fill=ACC)
        else:
            d.ellipse([P(rcx - 6.5), P(rcy - 6.5), P(rcx + 6.5), P(rcy + 6.5)], outline=(201, 198, 186), width=P(1.5))
        txt(d, cx + 34, cy + 13, title, ft(12.5, "b"), INK, anchor="la")
        if on:
            bw = tw("推荐", ft(9.5)) + 12
            rr(d, (cx + cardw - bw - 12, cy + 12, cx + cardw - 12, cy + 30), 9, fill=(201, 236, 223))
            txt(d, cx + cardw - 12 - bw / 2, cy + 21, "推荐", ft(9.5), (10, 95, 77), anchor="mm")
        # desc wrap
        fdesc = ft(11)
        chars = [(ch, False) for ch in desc]
        for j, ln in enumerate(charwrap(chars, fdesc, cardw - 26)[:2]):
            txt(d, cx + 13, cy + 38 + j * 15, "".join(c for c, _ in ln), fdesc, SUB, anchor="la")

    # 03
    step_num(356, "03")
    txt(d, 68, 348, "自动排除", ft(13, "b"), INK, anchor="la")
    exs = ["node_modules", ".git", r"C:\Windows", "$RECYCLE.BIN", "*.tmp"]
    ex = 68
    fe = ft(10.5, mono=True)
    for s in exs:
        w = tw(s, fe) + 14 + 12 + 8
        rr(d, (ex, 366, ex + w, 392), 7, fill=(243, 241, 234))
        txt(d, ex + 9, 379, s, fe, (109, 111, 102), anchor="lm")
        txt(d, ex + w - 12, 379, "×", ft(10), (179, 180, 171), anchor="mm")
        ex += w + 8
    txt(d, 68, 400, "默认跳过系统目录和开发缓存；之后可在设置里编辑。", ft(10.5), FAINT, anchor="la")

    # privacy
    rr(d, (26, 420, 914, 464), 10, fill=(230, 244, 238), outline=(213, 235, 225), width=1)
    d.rounded_rectangle([P(40), P(433), P(54), P(451)], radius=P(2), outline=ACC, width=P(1.6))
    d.arc([P(43), P(428), P(51), P(438)], 180, 360, fill=ACC, width=P(1.6))
    txt(d, 64, 443, "所有文本、向量和索引都只存在本机，不联网、不上传。断网也能搜。",
        ft(11.5), (49, 86, 75), anchor="lm")

    # footer
    d.line([P(0), P(490), P(W), P(490)], fill=LINE, width=P(1))
    fst, fstb = ft(11), ft(11, "b")
    fx, fy = 26, 517
    for s, bold in (("预计 ", 0), ("12,847 个文件", 1), (" · ", 0), ("约 3 分钟", 1), (" · 索引约 ", 0), ("410 MB", 1)):
        txt(d, fx, fy, s, fstb if bold else fst, (63, 65, 69) if bold else FAINT, anchor="lm")
        fx += tw(s, fstb if bold else fst)

    fb = ft(12.5)
    pw = tw("开始建立索引", fb) + 36
    px = 914 - pw
    rr(d, (px, 500, px + pw, 534), 8, fill=ACC)
    txt(d, px + pw / 2, 517, "开始建立索引", fb, (255, 255, 255), anchor="mm")
    gw = tw("稍后再说", fb) + 32
    gx = px - 9 - gw
    rr(d, (gx, 500, gx + gw, 534), 8, fill=(255, 255, 255), outline=LINE, width=1)
    txt(d, gx + gw / 2, 517, "稍后再说", fb, (74, 76, 80), anchor="mm")

    mask_round(win, 16)
    page.alpha_composite(win, (P(X), P(Y)))
    rr(ImageDraw.Draw(page), (X, Y, X + W - 0.5, Y + H - 0.5), 16, outline=(217, 213, 202), width=1)
    page.convert("RGB").save(OUT / "shot-c.png")
    print("saved shot-c.png")


if __name__ == "__main__":
    render_a()
    render_b()
    render_c()

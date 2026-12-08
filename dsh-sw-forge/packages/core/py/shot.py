# -*- coding: utf-8 -*-
"""
看：把 SaveBMP 抓出来的标准视角拼成一张多视图看板。

为什么不是"截个窗口"：
  · SolidWorks 图形区是 OpenGL 画的，PrintWindow 抓下来只有黑底和工具栏；
  · 抓屏要先把 SW 抢到前台，会打断用户手上的操作，还会把别的窗口一起截进来；
  · SaveBMP 是 SW 自己给的渲染出口，不需要窗口可见、不挑前后台、不脏屏幕。
    代价是只有图形区，没有特征树/工具栏——那部分交给 inspect 的 features 文本。

为什么不是一张图：
  单视角只能看到一个面的轮廓，"拉伸方向反了""少切了一个孔""圆角做成了倒角"
  这类错误在单个视角里经常躲在背面。四个标准视角（ISO/前/俯/右）+ 体积与
  包围盒写在同一张图上，图里图外两套证据才对得上。

取景为什么不靠 SW（这台机器上逐条实测，2026-12-07）：
  · ShowNamedView2 的 Name 要给 "*Top" / "*Isometric" 这种官方名字；只传
    ViewId、名字留空时视角"差一步"，俯视图里还留着一点透视。
  · ViewZoomtofit2 不可靠：返回成功、Scale2 几乎不动（1.5433 → 1.5656），
    模型照样溢出画面右侧和底部。所以不调它，也不用 Scale2 做闭路。
  · ViewZoomout / ViewZoomin 有效：6 次 Zoomout 把 Scale2 从 1.0 压到 0.335
    （每档 ≈ 0.833，等于把画面视野放大约 1.2 倍），10 次 Zoomin 升到 2.07。
    于是取景只用一个旋钮：**数拍子**。先量零件占画面多少，再按"每档占比重
    × 0.833"算要退几档，退到位重抓一张，复量确认。
  · 每次 ShowNamedView2 会把 Scale2 复位成 1.0，所以顺序必须是"先切视角、
    再取景"，不能反过来。

为什么只量、不裁：
  试过按暗像素把背景裁掉、把零件撑满格子，对**曲面件**是坏的：圆柱在正视里
  两侧轮廓是白面接白底，没有暗线可裁，裁框会把圆柱切掉一截。所以整幅画面
  等比贴进格子，零件居中、四周留 SW 自己的背景，保证"看得到全貌"。代价是
  曲面件留白偏多，这是拿可靠性换的。

输出格式：PNG（默认）或 JPG。视觉模型（vision_describe / 原生多模态）只吃
png/jpeg/webp/gif，BMP 会被拒——这是这个模块存在的直接原因。
"""

import math
import os
import shutil
import tempfile
import time

import sw_com

# swStandardViews_e（swconst.tlb 实测，勿改）。
# 第三项是 ShowNamedView2 的 Name：SW 官方示例里标准视图叫 "*Top" / "*Isometric"
# 这种带星号的名字，带上它视角才真的停在正交方向。
VIEWS = {
    "iso": (7, "ISO 等轴测", "*Isometric"),
    "front": (1, "前视 Front", "*Front"),
    "back": (2, "后视 Back", "*Back"),
    "left": (3, "左视 Left", "*Left"),
    "right": (4, "右视 Right", "*Right"),
    "top": (5, "俯视 Top", "*Top"),
    "bottom": (6, "仰视 Bottom", "*Bottom"),
    "trimetric": (8, "三轴测 Trimetric", "*Trimetric"),
    "dimetric": (9, "二轴测 Dimetric", "*Dimetric"),
}

# 默认四视图。顺序即排版顺序：先给"整体长什么样"，再给三个正交面。
DEFAULT_VIEWS = ["iso", "front", "top", "right"]

DEFAULT_SHOTS_DIR = r"D:\DSH-MODELING\work\shots"

# 视角切换之后等多久再截。切换是异步排进 SW 的 UI 线程的，立刻截会截到
# "切了一半"的画面。慢机器可用环境变量调大。
SWITCH_SETTLE_SEC = float(os.environ.get("SW_FORGE_VIEW_SETTLE", "0.35"))
ZOOM_SETTLE_SEC = float(os.environ.get("SW_FORGE_ZOOM_SETTLE", "0.22"))

# 取景目标：零件的暗线轮廓要占画面的这个比例。
# 0.55 留了余量——暗线只量得到"画得出来的边"，曲面件的白面轮廓量不到，
# 实际体积比这个数大一圈。宁小勿切：切掉半个件比件小一点更害事。
FILL_TARGET = 0.55
FILL_ACCEPT_LO = 0.40   # 落在这个区间就不再调
FILL_ACCEPT_HI = 0.72
ZOOM_STEP = 1.2         # 一档缩放等于视野的 1.2 倍
MAX_ZOOM_STEPS = 8
MAX_ROUNDS = 4          # 取景最多调四轮（贴边时每轮只退一档）

# 格子在整张看板里的高宽比（4:3，和 SW 默认图形区一致）
CELL_ASPECT = 0.75
# 零件在格子里最多占多少（再往外一点就是边线，别顶着边框）
CELL_FILL = 0.94
# 按轮廓裁剪时四周留的余量（按零件长边比例）
CROP_PAD = 0.06
# 抓图时按格子的多少倍先抓大图（裁剪时才不会糊）
CAPTURE_ZOOM = 1.35


def shots_dir(hint: str = "") -> str:
    raw = (hint or "").strip() or os.environ.get("SW_FORGE_SHOTS_DIR", "").strip()
    return raw or DEFAULT_SHOTS_DIR


def parse_views(value) -> list:
    """接受 "iso,top" / ["iso", "top"] / 中文别名，去重保序。"""
    if value is None or value == "" or value == []:
        return list(DEFAULT_VIEWS)

    if isinstance(value, str):
        raw = [p.strip() for p in value.replace("，", ",").split(",")]
    else:
        raw = [str(p).strip() for p in value]

    alias = {
        "等轴测": "iso", "等轴": "iso", "轴测": "iso", "iso": "iso",
        "前": "front", "前视": "front", "主视": "front",
        "后": "back", "后视": "back",
        "左": "left", "左视": "left",
        "右": "right", "右视": "right",
        "上": "top", "顶": "top", "俯": "top", "俯视": "top", "顶视": "top",
        "下": "bottom", "底": "bottom", "仰视": "bottom",
        "三轴测": "trimetric", "二轴测": "dimetric",
    }

    out, seen = [], set()
    for item in raw:
        if not item:
            continue
        key = alias.get(item.lower(), item.lower())
        if key not in VIEWS:
            raise sw_com.SwError(
                "BAD_REQUEST：不认识的视角 %r。可选：%s"
                % (item, " / ".join(VIEWS.keys()))
            )
        if key in seen:
            continue
        seen.add(key)
        out.append(key)
    return out or list(DEFAULT_VIEWS)


def _pil():
    try:
        from PIL import Image, ImageDraw, ImageFont  # noqa: F401
        return Image, ImageDraw, ImageFont
    except Exception as exc:  # noqa: BLE001
        raise sw_com.SwError(
            "PIL_MISSING：拼接视图要 Pillow，这台机器上的 Python 还没装"
            "（%s）。装一下：<python.exe> -m pip install pillow" % type(exc).__name__
        )


def _font(size: int):
    _, _, ImageFont = _pil()
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "arial.ttf"):
        path = os.path.join(r"C:\Windows\Fonts", name)
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:  # noqa: BLE001
                continue
    return ImageFont.load_default()


def _lum(px, x, y):
    r, g, b = px[x, y]
    return (r + g + b) / 3.0


def _bodies(doc):
    """零件里的实体。拿不到就返回空表（装配/工程图之类，走别的退路）。"""
    for body_type in (0, 1):  # 0=全部，1=实体
        try:
            arr = sw_com._value(doc, "GetBodies2", body_type, False)
        except Exception:  # noqa: BLE001
            continue
        if arr:
            try:
                return list(arr)
            except TypeError:
                return [arr]
    return []


def _hide_bodies(doc, hide, only_if_visible=True):
    """把实体藏起来/放出来。用来**拍一张纯背景**：同一视角、同一个画面，
    只是没有零件。返回动过的实体数。

    放回去时只放自己藏起来的那批（`only_if_visible`），别把用户本来就藏着的
    实体顺手点亮——那等于改了别人的模型显示状态。
    """
    n = 0
    for body in _bodies(doc):
        try:
            if hide and only_if_visible and not bool(sw_com._value(body, "Visible")):
                continue  # 本来就藏着，不用管
            body.HideBody(bool(hide))
            n += 1
        except Exception:  # noqa: BLE001
            continue
    return n


def _diff_bbox(cap_path: str, bg_path: str, thresh: int = 18, step: int = 0):
    """两张同视角的图相减：有零件的那张减掉纯背景那张，剩下的就是零件。

    这是最干净的一版判据，前面两版都不如它：
      · 背景渐变、白面白底、落影全都自动抵消——因为两张图的背景是同一帧；
      · 空零件（藏起来之后和原来一模一样）→ 差值为零 → 返回 None。
    阈值 18 是压住 BMP 量化噪声的：实测背景区差值基本 ≤ 6。
    """
    Image, _, _ = _pil()
    a = Image.open(cap_path).convert("RGB")
    b = Image.open(bg_path).convert("RGB")
    if a.size != b.size:
        b = b.resize(a.size)
    w, h = a.size
    pa, pb = a.load(), b.load()
    step = step or max(1, w // 400)

    x0, y0, x1, y1 = w, h, -1, -1
    hits = 0
    for y in range(0, h, step):
        for x in range(0, w, step):
            r1, g1, b1 = pa[x, y]
            r2, g2, b2 = pb[x, y]
            if (abs(r1 - r2) > thresh) or (abs(g1 - g2) > thresh) or (abs(b1 - b2) > thresh):
                hits += 1
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    if x1 < 0 or y1 < 0 or hits < 40:
        return None
    return (x0, y0, x1, y1)


def _bg_ref(px, w, y, band=8):
    """这一行的背景色。SW 场景背景是**竖向渐变**（上白下浅蓝）、横向均匀，
    所以左右两端那几列就是这一行的背景；取中位数，抗住偶尔被零件压到的列。"""
    vals = []
    for x in list(range(0, min(band, w))) + list(range(max(0, w - band), w)):
        vals.append(px[x, y])
    vals.sort(key=lambda c: c[0] + c[1] + c[2])
    return vals[len(vals) // 2]


def _model_bbox(bmp_path: str, step: int = 0):
    """量零件在这张图里占的范围。

    判据是"和同一行的背景色不一样"，不是"暗"。前两版都栽在这上面：
      · 判"中性/够亮"的时候，SW 背景最亮处就是纯白 (254,254,254)，整张图被
        当成零件，fill=1.00 死循环；
      · 判"亮度 < 110"的时候，能抓到黑边线，但**曲面件的白面接白底没有暗线**，
        圆柱正视量出来的框比真身窄一截，裁下去就把圆柱切掉一块。
    背景是竖向渐变、横向均匀的，于是每一行拿左右两端的中位数当这一行的背景，
    只要某个像素和它差得够多（任一通道 > 26），就是零件。这样白面也算得进来，
    因为它总有明暗/偏色，和那行背景对不上。

    返回 (minx, miny, maxx, maxy)；量不到（空零件）时返回 None。
    """
    Image, _, _ = _pil()
    im = Image.open(bmp_path).convert("RGB")
    w, h = im.size
    px = im.load()
    step = step or max(1, w // 400)

    x0, y0, x1, y1 = w, h, -1, -1
    hits = 0
    for y in range(0, h, step):
        ref = _bg_ref(px, w, y)
        rr, rg, rb = ref
        for x in range(0, w, step):
            r, g, b = px[x, y]
            if (abs(r - rr) > 26) or (abs(g - rg) > 26) or (abs(b - rb) > 26):
                hits += 1
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
    if x1 < 0 or y1 < 0 or hits < 200:
        return None
    return (x0, y0, x1, y1)


def _floor_shadows(doc, on):
    """开关地表落影（ISwScene.FloorShadows）。

    为什么非要管这个：SW 默认给零件投一片斜影，那片灰黑和零件贴在一起，
    "这一行背景色"的判据会把它算成零件的一部分，bbox 一路拖到画面角上，
    取景于是把零件缩得很小。关掉落影，画面里只剩零件本身，量出来的框才准。
    只是显示设置，不碰模型；关之前记下原值，退出时还原。
    取不到（老版本 / 接口缺失）就算了，只是图难看一点，不影响能不能看。
    """
    try:
        cfg = sw_com._value(doc, "GetActiveConfiguration")
        scene = sw_com._value(cfg, "GetScene")
        if scene is None:
            return None
        old = bool(sw_com._value(scene, "FloorShadows"))
        scene.FloorShadows = bool(on)
        return old
    except Exception:  # noqa: BLE001
        return None


def _switch_view(doc, view: str, notes: list):
    """切到标准视角。带 "*Top" 这种官方名字，切完才真的停在正交方向。"""
    view_id, _label, sw_name = VIEWS[view]
    try:
        sw_com._value(doc, "ShowNamedView2", sw_name, view_id)
        time.sleep(SWITCH_SETTLE_SEC)
    except Exception as exc:  # noqa: BLE001
        try:
            sw_com._value(doc, "ShowNamedView2", "", view_id)
            time.sleep(SWITCH_SETTLE_SEC)
        except Exception:  # noqa: BLE001
            notes.append("%s 视角切换失败（%s），按当前视角截" % (view, type(exc).__name__))


def _save(doc, path: str, w: int, h: int):
    ok = bool(sw_com._value(doc, "SaveBMP", path, w, h))
    if not ok or not os.path.exists(path) or os.path.getsize(path) < 1024:
        raise sw_com.SwError("VIEW_FAILED：SaveBMP 没写出图（%s）" % path)


def _fill_of(box, w, h):
    if not box:
        return 0.0
    return max((box[2] - box[0]) / float(w), (box[3] - box[1]) / float(h))


def _measure(doc, raw_path: str, w: int, h: int, notes: list, round_tag: str = ""):
    """量零件在当前画面里占多少。优先"藏起实体拍纯背景、两张相减"，
    这个办法拿不到实体时才退回按行背景色比较。"""
    _save(doc, raw_path, w, h)
    hidden = 0
    try:
        hidden = _hide_bodies(doc, True)
        if hidden:
            time.sleep(ZOOM_SETTLE_SEC)
            bg_path = raw_path.replace(".bmp", "-bg.bmp")
            _save(doc, bg_path, w, h)
            try:
                box = _diff_bbox(raw_path, bg_path)
            finally:
                os.remove(bg_path)
        else:
            box = None
    finally:
        if hidden:
            _hide_bodies(doc, False)
            time.sleep(ZOOM_SETTLE_SEC)
    if box is None:
        box = _model_bbox(raw_path)
    return box


def _touches_edge(box, w, h):
    return box[0] <= 2 or box[1] <= 2 or box[2] >= w - 3 or box[3] >= h - 3


def _framed_capture(doc, view: str, raw_path: str, w: int, h: int, notes: list):
    """切视角 → 量轮廓 → 数拍子缩放 → 复量。返回 (fill, box)。

    两类毛病分别治：
      · 占比超出接受区间 → 按"一档 = 视野 1.2 倍"算该缩几拍；
      · 轮廓贴到画面边缘（说明零件被切了）→ 无条件退一档再来。
    最后不管收敛没收敛，都按量到的轮廓裁图，所以贴边这种事必须在这里消掉。
    """
    _switch_view(doc, view, notes)

    box = _measure(doc, raw_path, w, h, notes)
    if box is None:
        return 0.0, None

    for _round in range(MAX_ROUNDS):
        fill = _fill_of(box, w, h)
        touching = _touches_edge(box, w, h)

        if touching:
            # 贴边可能是"真被切了"，也可能只是 SW 把零件摆得不居中（缩放点不在
            # 画面中心，实测如此）。两种情况都退一档再量：退得起就退，退到
            # 第四轮还贴边就按现状裁——反正裁完会居中，切掉的才叫真损失。
            steps, api = 1, "ViewZoomout"
            if _round == MAX_ROUNDS - 1:
                notes.append("%s 零件一直贴边，可能被画面切掉一点" % view)
                return fill, box
        elif fill > FILL_ACCEPT_HI:
            steps = int(math.ceil(math.log(fill / FILL_TARGET) / math.log(ZOOM_STEP)))
            api = "ViewZoomout"
        elif fill < FILL_ACCEPT_LO:
            steps = int(math.ceil(math.log(FILL_TARGET / fill) / math.log(ZOOM_STEP)))
            api = "ViewZoomin"
        else:
            return fill, box
        steps = max(1, min(MAX_ZOOM_STEPS, steps))

        try:
            for _ in range(steps):
                sw_com._value(doc, api)
                time.sleep(ZOOM_SETTLE_SEC)
        except Exception as exc:  # noqa: BLE001
            notes.append("%s %s 失败（%s），按当前画面裁" % (view, api, type(exc).__name__))
            return fill, box

        box = _measure(doc, raw_path, w, h, notes)
        if box is None:
            return 0.0, None

    fill = _fill_of(box, w, h)
    if not (FILL_ACCEPT_LO <= fill <= FILL_ACCEPT_HI):
        notes.append("%s 缩放没收敛（fill=%.2f）" % (view, fill))
    return fill, box


def _cell_image(raw_path: str, box, cell_w: int, cell_h: int, out_path: str):
    """按轮廓裁掉背景，等比缩放进格子、居中摆放。

    裁的时候四周留 CROP_PAD（按长边的比例），零件不会顶到格子上；等比缩放
    保证形状不变形；居中摆放顺带治了 SW"缩放不居中"的毛病。
    """
    Image, _, _ = _pil()
    im = Image.open(raw_path).convert("RGB")
    bg = im.getpixel((2, 2))

    if not box:
        canvas = Image.new("RGB", (cell_w, cell_h), bg)
        scale = min(cell_w / float(im.size[0]), cell_h / float(im.size[1]))
        new = (max(1, int(im.size[0] * scale)), max(1, int(im.size[1] * scale)))
        canvas.paste(im.resize(new, getattr(Image, "Resampling", Image).LANCZOS),
                     ((cell_w - new[0]) // 2, (cell_h - new[1]) // 2))
        canvas.save(out_path, "PNG")
        return

    x0, y0, x1, y1 = box
    bw, bh = max(1, x1 - x0), max(1, y1 - y0)
    pad = int(max(bw, bh) * CROP_PAD)
    crop = im.crop((max(0, x0 - pad), max(0, y0 - pad),
                   min(im.size[0], x1 + pad), min(im.size[1], y1 + pad)))

    canvas = Image.new("RGB", (cell_w, cell_h), bg)
    scale = min(cell_w * CELL_FILL / crop.size[0], cell_h * CELL_FILL / crop.size[1])
    new = (max(1, int(crop.size[0] * scale)), max(1, int(crop.size[1] * scale)))
    canvas.paste(crop.resize(new, getattr(Image, "Resampling", Image).LANCZOS),
                 ((cell_w - new[0]) // 2, (cell_h - new[1]) // 2))
    canvas.save(out_path, "PNG")


def _facts_text(facts: dict) -> str:
    if not facts:
        return ""
    parts = []
    vol = facts.get("volume_mm3")
    if vol is not None:
        parts.append("体积 %.1f mm³" % vol)
    area = facts.get("surface_area_mm2")
    if area is not None:
        parts.append("表面积 %.0f mm²" % area)
    box = facts.get("bbox") or {}
    size = box.get("size_mm")
    if size and len(size) == 3:
        parts.append("包围盒 %.1f×%.1f×%.1f mm" % (size[0], size[1], size[2]))
    return " ｜ ".join(parts)


def _compose(cells, out_path, fmt, title, subtitle, cols, total_w, quality):
    """拼看板：每格上方一条抬头写视角名（画在图像外面，不压零件），底部写数字。"""
    Image, ImageDraw, _ = _pil()

    gap = max(10, total_w // 150)
    grid_w = int((total_w - gap * (cols + 1)) / cols)
    grid_h = int(grid_w * CELL_ASPECT)
    head_h = max(20, int(grid_w / 26) + 12)
    rows = int(math.ceil(len(cells) / float(cols)))

    pad = gap
    title_font = _font(max(15, int(grid_w / 22)))
    foot_font = _font(max(11, int(grid_w / 30)))
    label_font = _font(max(12, int(grid_w / 26)))
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))

    title_h = title_off = 0
    if title:
        tb = probe.textbbox((0, 0), title, font=title_font)
        title_h = (tb[3] - tb[1]) + 10
        title_off = -tb[1]
    foot_h = foot_off = 0
    if subtitle:
        fb = probe.textbbox((0, 0), subtitle, font=foot_font)
        foot_h = (fb[3] - fb[1]) + 10
        foot_off = -fb[1]

    W = total_w
    H = pad + title_h + rows * (head_h + grid_h + gap) + foot_h + pad
    canvas = Image.new("RGB", (W, H), (28, 30, 34))
    draw = ImageDraw.Draw(canvas, "RGBA")

    if title:
        draw.text((pad, pad + title_off), title, font=title_font, fill=(235, 238, 242))

    for idx, cell in enumerate(cells):
        row, col = divmod(idx, cols)
        x = pad + col * (grid_w + gap)
        y = pad + title_h + row * (head_h + grid_h + gap)

        draw.rectangle([x, y, x + grid_w, y + head_h], fill=(44, 48, 54))
        lb = draw.textbbox((0, 0), cell["label"], font=label_font)
        draw.text((x + 8, y + (head_h - (lb[3] - lb[1])) // 2 - lb[1]),
                  cell["label"], font=label_font, fill=(235, 238, 242))

        img = Image.open(cell["path"]).convert("RGB")
        if img.size != (grid_w, grid_h):
            img = img.resize((grid_w, grid_h), getattr(Image, "Resampling", Image).LANCZOS)
        canvas.paste(img, (x, y + head_h))
        draw.rectangle([x, y, x + grid_w, y + head_h + grid_h], outline=(90, 96, 104))

    if subtitle:
        draw.text((pad, pad + title_h + rows * (head_h + grid_h + gap) + foot_off), subtitle,
                  font=foot_font, fill=(170, 178, 188))

    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    if fmt in ("jpg", "jpeg"):
        canvas.save(out_path, "JPEG", quality=quality, optimize=True)
    else:
        canvas.save(out_path, "PNG", optimize=True)
    return {"width": W, "height": H, "cellWidth": grid_w, "cellHeight": grid_h, "cols": cols}


def look(doc, out_path: str = "", views=None, total_w: int = 1400, cols: int = 2,
         title: str = "", facts: dict = None, quality: int = 88,
         keep_bmp: bool = False, annotate: bool = True) -> dict:
    """主入口：逐视角切图取景 → 拼看板 → 返回路径与数字。"""
    _pil()  # 早失败：PIL 不在就别让 SW 白跑四遍

    chosen = parse_views(views)
    cols = max(1, min(int(cols or 2), len(chosen)))
    total_w = max(600, min(int(total_w or 1400), 2400))
    quality = max(60, min(int(quality or 88), 95))

    # sw_forge_runtime 只在 forge_server 进程里存在（它把自己挂成这个别名），
    # 单独跑 shot.py 自测时按同样口径兜底。
    try:
        from sw_forge_runtime import _abs_path
        out_path = _abs_path(out_path)
    except Exception:  # noqa: BLE001
        out_path = os.path.abspath(os.path.expanduser(out_path))

    if not out_path:
        out_path = os.path.join(shots_dir(), "look-%s.png" % time.strftime("%Y%m%d-%H%M%S"))

    ext = os.path.splitext(out_path)[1].lower().lstrip(".")
    if ext not in ("png", "jpg", "jpeg"):
        raise sw_com.SwError("BAD_REQUEST：输出只支持 .png / .jpg，收到 %r" % ext)
    fmt = "jpg" if ext in ("jpg", "jpeg") else "png"

    if os.path.exists(out_path):
        try:
            os.remove(out_path)
        except OSError as exc:
            raise sw_com.SwError("FILE_LOCKED：看图目标删不掉 %s（%s）" % (out_path, exc))

    started = time.time()
    tmp_dir = tempfile.mkdtemp(prefix="swforge-look-")
    cells, notes, failed = [], [], []

    gap = max(10, total_w // 150)
    cell_w = int((total_w - gap * (cols + 1)) / cols)
    cell_h = int(cell_w * CELL_ASPECT)
    # 抓图尺寸比格子大一圈：裁完之后还要缩，抓小了会糊
    cap_w, cap_h = int(cell_w * CAPTURE_ZOOM), int(cell_h * CAPTURE_ZOOM)

    # 关掉落影再量：影子和零件贴在一起，会把"占多少画面"量虚。
    shadow_old = _floor_shadows(doc, False)
    try:
        for view in chosen:
            raw = os.path.join(tmp_dir, "raw-%s.bmp" % view)
            try:
                fill, box = _framed_capture(doc, view, raw, cap_w, cap_h, notes)
                cell_path = os.path.join(tmp_dir, "cell-%s.png" % view)
                _cell_image(raw, box, cell_w, cell_h, cell_path)
                cells.append({
                    "view": view,
                    "label": VIEWS[view][1],
                    "path": cell_path,
                    "fill": round(fill, 3),
                })
            except Exception as exc:  # noqa: BLE001
                failed.append({"view": view, "error": str(exc)})

        if not cells:
            raise sw_com.SwError(
                "VIEW_FAILED：%d 个视角一张都没截出来（%s）"
                % (len(chosen), failed[0]["error"] if failed else "未知原因")
            )

        subtitle = _facts_text(facts) if annotate else ""
        lay = _compose(cells, out_path, fmt, title or "", subtitle, min(cols, len(cells)),
                       total_w, quality)
    finally:
        if shadow_old is not None:
            _floor_shadows(doc, shadow_old)
        if keep_bmp:
            keep_dir = shots_dir()
            os.makedirs(keep_dir, exist_ok=True)
            for name in os.listdir(tmp_dir):
                if name.startswith("raw-"):
                    try:
                        shutil.move(os.path.join(tmp_dir, name), os.path.join(keep_dir, name))
                    except Exception:  # noqa: BLE001
                        pass
        shutil.rmtree(tmp_dir, ignore_errors=True)

    data = {
        "ok": True,
        "path": out_path,
        "bytes": os.path.getsize(out_path),
        "format": fmt,
        "width": lay["width"],
        "height": lay["height"],
        "cellWidth": lay["cellWidth"],
        "cellHeight": lay["cellHeight"],
        "views": [{"view": c["view"], "label": c["label"], "fill": c["fill"]} for c in cells],
        "facts": subtitle,
        "elapsedMs": int((time.time() - started) * 1000),
    }
    if failed:
        data["failed"] = failed
    if notes:
        data["notes"] = notes
    return data

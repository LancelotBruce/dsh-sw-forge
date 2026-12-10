# -*- coding: utf-8 -*-
"""
标准孔（路线 B：自研参数化标准孔，不依赖 Toolbox）。

────────────────────────────────────────────────────────────
为什么自研，而不是 HoleWizard5
────────────────────────────────────────────────────────────
2026-12-11 实测：本机 IsldWorks.GetHoleStandardsData 能读出标准表
（GB 的标准索引 = 13），但 GetFastenerTypes 对 GB / ANSI Inch /
ANSI Metric / ISO / DIN 全部返回 False，GetFastenerTableTypes 同样
全 False，HoleWizard5 在 6 个可用孔类型档位 × 2 种选择顺序下全部
返回 None 且只耗 0.1 s（快速失败）。根因是 Toolbox add-in 没注册
（注册表 Addins 里没有任何 Toolbox 项），数据文件与 DLL 却都在。
强挂注册表会引入不可控的软件状态漂移，故改走几何等效路径。

等效路径精度已在 M6 柱形沉孔上验收：解析切除 1049.1663 mm³，
实测 46950.8337 mm³（板 48000），偏差 -0.0000%。

────────────────────────────────────────────────────────────
批处理约束（用户 2026-12-11 拍板）
────────────────────────────────────────────────────────────
1. 所有通孔圆画在同一张草图，一次 through_all 切除；
2. 所有沉孔圆画在第二张草图，一次定深 h 切除；
3. 因此 1 个孔和 10 个孔，特征树都只多 2 个切除特征。

────────────────────────────────────────────────────────────
规格表口径
────────────────────────────────────────────────────────────
GB/T 70.1 内六角圆柱头螺钉的沉孔（柱形沉孔）：
  通孔径 d 走 GB/T 5277 三档（close 精装配 / medium 中等 / loose 粗装配），
  沉孔径 D 与沉孔深 h 按螺钉头 dk、k 加常用余量给出工程推荐值。
表值可被调用参数覆盖（through_dia_mm / cb_dia_mm / cb_depth_mm）。

状态：0.5.0-alpha，1 个 op（hole_std），实机待验收。
"""

import math

import sw_com
from sw_forge_runtime import _sw, _target_doc, log

MM = 0.001  # 米→毫米


# ------------------------------------------------------------ 规格表
# through: GB/T 5277 通孔（细/中/粗）
# cb_dia / cb_depth: 柱形沉孔 D / h（按 GB/T 70.1 螺钉头 dk / k 加余量）
HOLE_SPECS = {
    "GB/T 70.1": {
        "M3": {"dk": 5.5, "k": 3.0, "cb_dia": 6.0, "cb_depth": 3.0,
               "through": {"close": 3.2, "medium": 3.4, "loose": 3.6}},
        "M4": {"dk": 7.0, "k": 4.0, "cb_dia": 8.0, "cb_depth": 4.0,
               "through": {"close": 4.3, "medium": 4.5, "loose": 4.8}},
        "M5": {"dk": 8.5, "k": 5.0, "cb_dia": 9.5, "cb_depth": 5.0,
               "through": {"close": 5.3, "medium": 5.5, "loose": 5.8}},
        "M6": {"dk": 10.0, "k": 6.0, "cb_dia": 11.0, "cb_depth": 6.0,
               "through": {"close": 6.4, "medium": 6.6, "loose": 7.0}},
        "M8": {"dk": 13.0, "k": 8.0, "cb_dia": 14.0, "cb_depth": 8.0,
               "through": {"close": 8.4, "medium": 9.0, "loose": 10.0}},
        "M10": {"dk": 16.0, "k": 10.0, "cb_dia": 17.5, "cb_depth": 10.0,
                "through": {"close": 10.5, "medium": 11.0, "loose": 12.0}},
        "M12": {"dk": 18.0, "k": 12.0, "cb_dia": 20.0, "cb_depth": 12.0,
                "through": {"close": 13.0, "medium": 13.5, "loose": 14.0}},
    },
}

STANDARDS = tuple(HOLE_SPECS)
FITS = ("close", "medium", "loose")
TYPES = ("counterbore", "through")


def specs_table(standard="GB/T 70.1"):
    """给上层（JS 工具 / dfm 校验）用的只读规格表副本。"""
    std = HOLE_SPECS.get(standard)
    if std is None:
        raise sw_com.SwError(
            "BAD_REQUEST：不支持的标准 %r，可选 %s" % (standard, list(STANDARDS)))
    return {size: dict(spec, through=dict(spec["through"])) for size, spec in std.items()}


def _pt3(p, what):
    vals = [float(v) for v in p[:3]]
    if len(vals) != 3:
        raise sw_com.SwError("BAD_REQUEST：%s 需要 [x, y, z] mm，收到 %r" % (what, p))
    return vals


def _resolve(args):
    standard = str(args.get("standard") or "GB/T 70.1").strip()
    size = str(args.get("size") or "").strip().upper()
    fit = str(args.get("fit") or "medium").strip().lower()
    kind = str(args.get("type") or "counterbore").strip().lower()
    if kind not in TYPES:
        raise sw_com.SwError("BAD_REQUEST：type 只能是 %s，收到 %r" % (list(TYPES), kind))
    if fit not in FITS:
        raise sw_com.SwError("BAD_REQUEST：fit 只能是 %s，收到 %r" % (list(FITS), fit))
    table = HOLE_SPECS.get(standard)
    if table is None:
        raise sw_com.SwError(
            "BAD_REQUEST：不支持的标准 %r，可选 %s" % (standard, list(STANDARDS)))
    if size not in table:
        raise sw_com.SwError(
            "BAD_REQUEST：%s 没有规格 %r，可选 %s" % (standard, size, list(table)))
    spec = table[size]
    through_d = float(args.get("through_dia_mm") or spec["through"][fit])
    cb_d = float(args.get("cb_dia_mm") or spec["cb_dia"])
    cb_h = float(args.get("cb_depth_mm") or spec["cb_depth"])
    if through_d <= 0 or cb_d <= 0 or cb_h <= 0:
        raise sw_com.SwError("BAD_REQUEST：孔径与沉孔深必须为正")
    if cb_d <= through_d:
        raise sw_com.SwError(
            "BAD_REQUEST：沉孔径 %.2f 必须大于通孔径 %.2f" % (cb_d, through_d))
    return kind, standard, size, fit, through_d, cb_d, cb_h, spec


def _rename(doc, feat_name, new_name):
    """给特征改名（顺带把标准信息写进特征名，供 dfm 自检解析孔径）。

    IFeature.Name 是可写属性；改名失败不影响几何，返回 False 让调用方知情。
    """
    if not new_name or not feat_name or new_name == feat_name:
        return False
    try:
        feat = sw_com.find_feature(doc, feat_name)
        if feat is None:
            return False
        feat.Name = new_name
        return True
    except Exception as exc:  # noqa: BLE001
        log("hole_std 改名失败 %s -> %s：%s" % (feat_name, new_name, exc))
        return False


def _anchor_candidates(face_point, offset=6.0):
    """沉孔草图要复用同一张面，但面心可能已经落在刚切掉的通孔里。

    _sketch_face_core 按"点到面包围盒的距离"打分，所以沿 x/y 平移一点
    仍然命中同一张面；这里给一串候选锚点按序试。
    """
    x, y, z = face_point
    return [
        [x, y, z],
        [x + offset, y, z], [x - offset, y, z],
        [x, y + offset, z], [x, y - offset, z],
        [x + offset, y + offset, z], [x - offset, y - offset, z],
        [x + 2 * offset, y, z], [x, y + 2 * offset, z],
    ]


def _sketch_circles_on_face(doc, face_point, normal, centers, diameter_mm):
    """在面上画一批等径圆，返回 sketch_on_face 的结果。带锚点重试。"""
    errors = []
    for anchor in _anchor_candidates(face_point):
        entities = [{"type": "circle", "center": list(c), "diameter": float(diameter_mm)}
                    for c in centers]
        try:
            got = sw_com.sketch_on_face(doc, point_mm=anchor, normal=normal, entities=entities)
        except Exception as exc:  # noqa: BLE001
            errors.append("%s(%s)" % (type(exc).__name__, exc))
            continue
        if got.get("segments", 0) >= len(centers):
            got["anchor_mm"] = anchor
            return got
        errors.append("segments=%s<%s @ %s" % (got.get("segments"), len(centers), anchor))
    raise sw_com.SwError(
        "COM_ERROR：面上画 %s 个 Ø%.2f 圆全部失败：%s"
        % (len(centers), diameter_mm, "；".join(errors[:6])))


def hole_std(args):
    """标准孔：GB/T 70.1 柱形沉孔 / 光面通孔，多点批处理只产生 2 个切除特征。"""
    doc = _target_doc(_sw(args), args)
    kind, standard, size, fit, through_d, cb_d, cb_h, spec = _resolve(args)

    raw_positions = args.get("positions") or []
    if isinstance(raw_positions, (list, tuple)) and raw_positions and \
            not isinstance(raw_positions[0], (list, tuple)):
        raw_positions = [raw_positions]
    if not raw_positions:
        raise sw_com.SwError("BAD_REQUEST：positions 至少给 1 个点 [x, y, z] mm")
    positions = [_pt3(p, "positions[%d]" % i) for i, p in enumerate(raw_positions)]

    face_point = args.get("face_point_mm")
    if face_point is None:
        # 没给就打 positions 的形心所在的那张面（通常就是孔所在平面）
        face_point = [
            sum(p[0] for p in positions) / len(positions),
            sum(p[1] for p in positions) / len(positions),
            sum(p[2] for p in positions) / len(positions),
        ]
    face_point = _pt3(face_point, "face_point_mm")
    normal = args.get("face_normal") or None

    # ---- 第一步：所有通孔圆同一张草图，一次 through_all
    sk1 = _sketch_circles_on_face(doc, face_point, normal, positions, through_d)
    cut1_label = "Ø%g通孔-%s-%s" % (through_d, standard.replace("/", ""), size)
    cut1 = sw_com.extrude(doc, sk1["name"], depth_mm=10.0, end="through_all", cut=True)
    renamed1 = _rename(doc, cut1.get("name"), cut1_label)
    cut1_name = cut1_label if renamed1 else cut1.get("name")
    log("hole_std 通孔：%s 个 Ø%.2f，特征 %s" % (len(positions), through_d, cut1_name))

    features = [{"role": "through", "name": cut1_name, "sketch": sk1["name"],
                 "diameter_mm": through_d, "end": "through_all"}]
    holes = [{
        "id": "H%d" % (i + 1),
        "position_mm": p,
        "diameter_mm": through_d,
        "depth_mm": None,          # through_all：深度由板厚决定
        "end": "through_all",
    } for i, p in enumerate(positions)]

    # ---- 第二步：沉孔圆单独一张草图，一次定深 h（只对 counterbore）
    cut2_name = None
    sk2_name = None
    if kind == "counterbore":
        sk2 = _sketch_circles_on_face(doc, face_point, normal, positions, cb_d)
        cut2_label = "Ø%g沉孔深%g-%s-%s" % (cb_d, cb_h, standard.replace("/", ""), size)
        cut2 = sw_com.extrude(doc, sk2["name"], depth_mm=cb_h, end="blind", cut=True)
        renamed2 = _rename(doc, cut2.get("name"), cut2_label)
        cut2_name = cut2_label if renamed2 else cut2.get("name")
        sk2_name = sk2["name"]
        features.append({"role": "counterbore", "name": cut2_name, "sketch": sk2_name,
                         "diameter_mm": cb_d, "depth_mm": cb_h, "end": "blind"})
        for h in holes:
            h["cb_diameter_mm"] = cb_d
            h["cb_depth_mm"] = cb_h
        log("hole_std 沉孔：%s 个 Ø%.2f 深 %.2f，特征 %s"
            % (len(positions), cb_d, cb_h, cut2_name))

    # 单孔解析切除（通孔部分不含板厚，只给沉孔环的确定值）
    ring = math.pi * ((cb_d / 2.0) ** 2 - (through_d / 2.0) ** 2) * cb_h

    return {
        "ok": True,
        "op": "hole_std",
        "type": kind,
        "standard": standard,
        "size": size,
        "fit": fit,
        "throughDiaMm": through_d,
        "cbDiaMm": cb_d if kind == "counterbore" else None,
        "cbDepthMm": cb_h if kind == "counterbore" else None,
        "head": {"dk_mm": spec["dk"], "k_mm": spec["k"]},
        "count": len(positions),
        "features": features,
        "cutFeatureCount": len(features),
        "holes": holes,
        # 可直接塞给 dfm_review 的 holes 入参（补 holesAuto 的短板）
        "dfmHoles": [{"id": h["id"], "diameter_mm": h["diameter_mm"],
                      "depth_mm": h["depth_mm"]} for h in holes],
        "counterboreRingMm3Each": ring if kind == "counterbore" else 0.0,
        "message": "%s %s(%s)：%d 个孔，通孔 Ø%.2f%s，切除特征 %d 个"
                   % (standard, size, fit, len(positions), through_d,
                      ("，沉孔 Ø%.2f 深 %.2f" % (cb_d, cb_h)) if kind == "counterbore" else "",
                      len(features)),
    }


def table(args):
    """把内置规格表整表吐出来（前端/文档/校验用）。"""
    standard = str(args.get("standard") or "GB/T 70.1").strip()
    return {
        "ok": True,
        "op": "hole_table",
        "standard": standard,
        "fits": list(FITS),
        "specs": specs_table(standard),
        "message": "%s 规格 %d 档：%s" % (standard, len(specs_table(standard)),
                                     ", ".join(specs_table(standard))),
    }


OPS = {
    "hole_std": hole_std,
    "hole_table": table,
}
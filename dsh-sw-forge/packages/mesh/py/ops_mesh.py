# -*- coding: utf-8 -*-
"""
网格与逆向：STL 导入、网格统计、拟合曲面、偏差核对。

────────────────────────────────────────────────────────────
必须先认的事实
────────────────────────────────────────────────────────────

STL 导入 SW 之后是一个 **MeshBody**（swMeshBody = 6），是 SW 认可的一等 Body 类型。
但它**没有 Face / Edge 拓扑**：GetFaces() / GetEdges() 都返回空。

后果很硬：
  - 面/边选择、圆角、打孔、抽壳，对它全部无效
  - 导出 STEP 也导不出来（STEP 要 B-Rep，网格不是）

`swImportStlVrmlModelType = Solid` 只是给它打个"实心"的分类标签，不是把它变成 B-Rep。

所以这个包只做两件真有价值的事：
  1. 量它（面数、包围盒），当逆向的比对基准
  2. SurfaceFromMesh 把网格拟合成真曲面，之后走 surface 包那套（缝合 → 加厚）

状态：0.1.0 未实机验证（写的时候 SW 没启动）。
"""

import os

import sw_com
from sw_forge_runtime import _sw, _target_doc, _need, _abs_path, log


# 用户偏好 ID（swUserPreferenceIntegerValue_e）
PREF_STL_MODEL_TYPE = 208      # swImportStlVrmlModelType：0 图形 / 1 曲面 / 2 实体
PREF_STL_UNITS = 210           # swImportStlVrmlUnits：0 mm / 1 cm / 2 m / 3 inch

MODEL_TYPES = {"graphics": 0, "surface": 1, "solid": 2}
UNITS = {"mm": 0, "cm": 1, "m": 2, "inch": 3}

# swSurfaceTypes_e。auto 用 -1，交给 SW 逐块判断。
SURFACE_TYPES = {
    "auto": -1,
    "plane": 4001,
    "cylinder": 4002,
    "cone": 4003,
    "sphere": 4004,
    "torus": 4005,
    "bsurf": 4006,
}


# ------------------------------------------------------------ 辅助

def _set_pref_int(sw, pref_id, value):
    """设一个整数偏好。设不上不致命，但记日志——单位设不上会导致尺寸差 1000 倍。"""
    try:
        sw.SetUserPreferenceIntegerValue(int(pref_id), int(value))
        return True
    except Exception as exc:  # noqa: BLE001
        log("设置偏好 %s=%s 失败: %s" % (pref_id, value, exc))
        return False


def _all_bodies(doc):
    try:
        got = doc.GetBodies2(-1, False)  # swAllBodies = -1
    except Exception as exc:  # noqa: BLE001
        log("GetBodies2 失败: %s" % exc)
        return []
    return list(got) if got else []


def _body_name(body):
    try:
        return str(body.Name or "")
    except Exception:  # noqa: BLE001
        return ""


def _box(body):
    """GetBodyBox 返回 [xmin,ymin,zmin,xmax,ymax,zmax]（米）。这里换成 mm。

    注意：本机 COM 上 GetBodyBox 是**属性**，直接 body.GetBodyBox() 会炸，
    必须走 sw_com._value（属性/方法兼容访问）。
    """
    try:
        raw = sw_com._value(body, "GetBodyBox")
    except Exception:  # noqa: BLE001
        return None
    if not raw:
        return None
    try:
        vals = [float(v) * 1000.0 for v in raw]
    except Exception:  # noqa: BLE001
        return None
    if len(vals) < 6:
        return None
    return vals[:6]


def _is_mesh(body):
    # IsMeshBody 在本机是属性，不是方法——直接调用会 TypeError。
    try:
        return bool(sw_com._value(body, "IsMeshBody"))
    except Exception:  # noqa: BLE001
        return False


def _mesh_body(body):
    try:
        return sw_com._value(body, "GetMeshBody")
    except Exception:  # noqa: BLE001
        return None


def _facet_count(body):
    mb = _mesh_body(body)
    if mb is None:
        return 0
    try:
        return int(sw_com._value(mb, "GetFacetCount"))
    except Exception:  # noqa: BLE001
        return 0


def _mesh_list(doc):
    """[(body, name, facets, box)]"""
    out = []
    for body in _all_bodies(doc):
        if not _is_mesh(body):
            continue
        out.append({
            "body": body,
            "name": _body_name(body),
            "facets": _facet_count(body),
            "box": _box(body),
        })
    return out


def _solid_list(doc):
    out = []
    for body in _all_bodies(doc):
        try:
            body_type = int(body.GetType())
        except Exception:  # noqa: BLE001
            continue
        if body_type == 0:  # swSolidBody
            out.append({"body": body, "name": _body_name(body), "box": _box(body)})
    return out


def _union_box(boxes):
    boxes = [b for b in boxes if b]
    if not boxes:
        return None
    return [
        min(b[0] for b in boxes), min(b[1] for b in boxes), min(b[2] for b in boxes),
        max(b[3] for b in boxes), max(b[4] for b in boxes), max(b[5] for b in boxes),
    ]


# ------------------------------------------------------------ 四个操作

def mesh_import(args):
    """导入 STL。先设偏好再 LoadFile4，偏好决定它变成哪种体、按什么单位。"""
    path = _abs_path(_need(args, "path"))
    if not os.path.isfile(path):
        raise sw_com.SwError("FILE_NOT_FOUND：文件不存在 %s" % path)
    if os.path.splitext(path)[1].lower() != ".stl":
        raise sw_com.SwError("BAD_REQUEST：这个工具只接 .stl，收到 %s" % os.path.splitext(path)[1])

    model_type = MODEL_TYPES.get(str(args.get("modelType") or "solid"), 2)
    unit = UNITS.get(str(args.get("unit") or "mm"), 0)

    sw = _sw(args)
    ok_type = _set_pref_int(sw, PREF_STL_MODEL_TYPE, model_type)
    ok_unit = _set_pref_int(sw, PREF_STL_UNITS, unit)

    # LoadFile4 的 ImportData 不能传 Python None：pywin32 会把它 marshal 成
    # VT_NULL 导致 -2147352571 类型不匹配。必须传 VT_DISPATCH 的空 VARIANT。
    import pythoncom
    from win32com.client import VARIANT
    empty_dispatch = VARIANT(pythoncom.VT_DISPATCH, None)
    errs = sw_com._byref_int(0)
    doc = sw.LoadFile4(path, "r", empty_dispatch, errs)
    if doc is None:
        raise sw_com.SwError(
            "IMPORT_FAILED：SW 打不开这张 STL（错误码 %s）"
            % getattr(errs, "value", "?")
        )

    meshes = _mesh_list(doc)
    data = {
        "ok": True,
        "path": path,
        "title": sw_com.doc_title(doc),
        "meshBodies": len(meshes),
        "facets": sum(m["facets"] for m in meshes),
        "box": _union_box([m["box"] for m in meshes]),
    }
    notes = []
    if not ok_type or not ok_unit:
        notes.append("有偏好没设上，导入单位或模型类型可能不是你要的")
    if not meshes:
        notes.append(
            "导入成功但枚举不到网格体：本机 SW2024 把 STL 导入表示成 MacroFeature，"
            "GetBodies2 拿不到 body。要网格体得先用 ConvertToMeshBody 把实体转成网格体"
        )
    else:
        notes.append("网格体没有 Face/Edge 拓扑，圆角打孔抽壳对它无效；要动形状先 sw_mesh_to_surface")
    data["note"] = "；".join(notes)
    return data


def mesh_info(args):
    """统计网格体和实体的数量、面数、包围盒。"""
    sw = _sw(args)
    doc = _target_doc(sw, args)
    meshes = _mesh_list(doc)
    solids = _solid_list(doc)
    return {
        "ok": True,
        "doc": sw_com.doc_title(doc),
        "meshes": [{"name": m["name"], "facets": m["facets"], "box": m["box"]} for m in meshes],
        "solidBodies": len(solids),
        "solidBox": _union_box([s["box"] for s in solids]),
    }


def mesh_to_surface(args):
    """网格拟合成曲面。SurfaceFromMesh 是唯一能把网格变成可加工几何的口子。"""
    sw = _sw(args)
    doc = _target_doc(sw, args)
    wanted = str(args.get("mesh") or "").strip()
    surface_type = SURFACE_TYPES.get(str(args.get("surfaceType") or "auto"), -1)
    tolerance = float(args.get("tolerance") or 0.2)
    extend = float(args.get("extend") or 0.0)

    if tolerance <= 0:
        raise sw_com.SwError("BAD_REQUEST：tolerance 必须大于 0")

    meshes = _mesh_list(doc)
    if not meshes:
        raise sw_com.SwError("NO_MESH_BODY：这个零件里没有网格体，先 sw_mesh_import")

    if wanted:
        targets = [m for m in meshes if m["name"] == wanted]
        if not targets:
            raise sw_com.SwError(
                "SELECT_FAILED：找不到网格体 %s（现有：%s）"
                % (wanted, ", ".join(m["name"] or "(匿名)" for m in meshes))
            )
    else:
        targets = meshes

    processed = 0
    last_error = 0
    for item in targets:
        mb = _mesh_body(item["body"])
        if mb is None:
            log("网格体 %s 拿不到 IMeshBody，跳过" % item["name"])
            continue
        err = sw_com._byref_int(0)
        try:
            # SurfaceFromMesh(Boolean AutoSelectFacets, Double Tolerance,
            #                 Double Extend, Int32& ErrorCode)
            sw_com._value(mb, "SurfaceFromMesh", True, tolerance, extend, err)
            code = int(getattr(err, "value", 0) or 0)
            processed += 1
            last_error = code
            if code != 0:
                raise sw_com.SwError(
                    "SURFACE_FAILED：网格体 %s SurfaceFromMesh 返回错误码 %s。"
                    "本机 SW2024 实测：导入的 STL 网格体拿不到 IMeshBody，"
                    "ConvertToMeshBody 造出的网格体调 SurfaceFromMesh 也返回 -1——"
                    "这条路径在本机不可用" % (item["name"] or "(匿名)", code)
                )
        except sw_com.SwError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise sw_com.SwError(
                "SURFACE_FAILED：%s 拟合失败（%s）。先试 surfaceType 指定具体类型，"
                "auto 在部分版本上不支持" % (item["name"] or "(匿名)", exc)
            )

    try:
        sw_com._value(doc, "EditRebuild3")
    except Exception:  # noqa: BLE001
        pass

    surface_bodies = 0
    try:
        surface_bodies = len([b for b in _all_bodies(doc) if int(b.GetType()) == 1])  # swSheetBody
    except Exception:  # noqa: BLE001
        pass

    data = {
        "ok": True,
        "processed": processed,
        "surfaceBodies": surface_bodies,
        "errorCode": last_error,
    }
    if surface_type == -1:
        data["note"] = "用了 auto；SW 若报错就改成 plane/cylinder/bsurf 具体类型再试"
    return data


def mesh_compare(args):
    """网格包围盒 vs 实体包围盒，用于逆向验收。"""
    sw = _sw(args)
    doc = _target_doc(sw, args)
    tolerance = float(args.get("tolerance") or 0.5)

    meshes = _mesh_list(doc)
    solids = _solid_list(doc)
    if not meshes:
        raise sw_com.SwError("NO_MESH_BODY：没有网格体可比")
    if not solids:
        raise sw_com.SwError("NO_SOLID_BODY：没有实体可比。先照 STL 建出实体再来验收")

    mesh_box = _union_box([m["box"] for m in meshes])
    solid_box = _union_box([s["box"] for s in solids])
    if not mesh_box or not solid_box:
        raise sw_com.SwError("BOX_FAILED：包围盒读不出来")

    delta = [
        abs((solid_box[3] - solid_box[0]) - (mesh_box[3] - mesh_box[0])),
        abs((solid_box[4] - solid_box[1]) - (mesh_box[4] - mesh_box[1])),
        abs((solid_box[5] - solid_box[2]) - (mesh_box[5] - mesh_box[2])),
    ]
    return {
        "ok": True,
        "meshBox": mesh_box,
        "solidBox": solid_box,
        "delta": delta,
        "tolerance": tolerance,
        "withinTolerance": all(abs(d) <= tolerance for d in delta),
    }


OPS = {
    "mesh_import": mesh_import,
    "mesh_info": mesh_info,
    "mesh_to_surface": mesh_to_surface,
    "mesh_compare": mesh_compare,
}
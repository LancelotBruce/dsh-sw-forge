# -*- coding: utf-8 -*-
"""
装配 / 干涉 / BOM / 参数扫描 —— 核心包补的四个 op。

  assembly      装配文档的组件账：list / insert / fix / float
  interference  干涉检查：重叠的组件对与重叠体积
  bom           物料明细：按"文件+配置"聚合数量
  study         参数扫描：一批尺寸变体跑一遍，读体积与包围盒，结束恢复原值

为什么放核心包而不是再开一个包：这四个 op 都只操作"当前活动文档"，
不需要单独的 python 进程。再开一个包就要再加一条 bundles 项、再重启一次
DSH，收益不抵成本。

不在这里的：装配**配合**（mate）。它要跨组件选面、要处理对齐/翻转，
坑比"插入+固定"多一个量级，单独排期——本轮先把"能装、能量、能查重、
能扫参数"这四件事做出来。

错误口径沿用 "CODE: 一句话"，码表与 dsh-solidworks 对齐：
  WRONG_DOC_TYPE / FILE_NOT_FOUND / NO_ACTIVE_DOC / BAD_REQUEST /
  COM_NULL / COM_ERROR / TIMEOUT
"""

import os
import time

import pythoncom

import sw_com
from sw_forge_runtime import _target_doc, _need, _abs_path, log

MM = 1000.0  # SolidWorks 内部长度单位是米，对外一律 mm

# 文档类型
PART, ASSEMBLY, DRAWING = 1, 2, 3


# ------------------------------------------------------------ 共用

def _doc_kind(doc):
    try:
        return int(sw_com._doc_type(doc))
    except Exception:  # noqa: BLE001
        return 0


def _require_assembly(doc, what):
    kind = _doc_kind(doc)
    if kind != ASSEMBLY:
        raise sw_com.SwError(
            "WRONG_DOC_TYPE：%s 只作用于装配体，当前文档类型是 %s（1=零件 2=装配 3=工程图）"
            % (what, kind or "未知")
        )


def _components(doc, top_only=True):
    """组件列表。GetComponents(TopLevelOnly) 是最稳的一条路。"""
    try:
        raw = doc.GetComponents(bool(top_only))
    except Exception as exc:  # noqa: BLE001
        raise sw_com.SwError("COM_ERROR：取组件列表失败（%s: %s）" % (type(exc).__name__, exc))
    return list(raw) if raw else []


def _comp_name(comp):
    for getter in ("Name2", "Name"):
        try:
            value = sw_com._value(comp, getter)
            if value:
                return str(value)
        except Exception:  # noqa: BLE001
            continue
    return "(无名)"


def _comp_info(comp):
    info = {"name": _comp_name(comp)}
    # 注意：本机 SW 把 GetPathName 暴露成**属性**，直接调用会 TypeError('str' object is not callable)，
    # 早先的版本用 comp.GetPathName() 取路径，异常被吞后 path 恒为空，BOM 全成了"虚拟件"。
    # 统一走 sw_com._value 的兼容访问。
    for key, getter in (("path", "GetPathName"), ("config", "ReferencedConfiguration")):
        try:
            info[key] = str(sw_com._value(comp, getter) or "")
        except Exception:  # noqa: BLE001
            info[key] = ""
    for key, getter in (("fixed", "IsFixed"), ("suppressed", "IsSuppressed")):
        try:
            info[key] = bool(sw_com._value(comp, getter))
        except Exception:  # noqa: BLE001
            info[key] = None
    if not info["path"]:
        info["note"] = "未落盘的虚拟件"
    return info


def _match_component(comps, wanted):
    """按 Name2 全名或"零件名"前缀找组件。返回 (命中, 未命中的名字)。"""
    hits, missing = [], []
    for name in wanted:
        key = str(name or "").strip()
        if not key:
            continue
        for comp in comps:
            full = _comp_name(comp)
            if full == key or full.split("-", 1)[0] == key:
                if comp not in hits:
                    hits.append(comp)
                break
        else:
            missing.append(key)
    return hits, missing


def _comp_position(comp):
    """组件平移（mm）。本机 ArrayData 实测：前 9 个是 3×3 旋转，第 10~12 个是平移（米）。"""
    try:
        data = [float(v) for v in sw_com._value(sw_com._value(comp, "Transform2"), "ArrayData")]
    except Exception:  # noqa: BLE001
        return None
    if len(data) < 12:
        return None
    return [round(v * MM, 2) for v in data[9:12]]


def _select_one(doc, comp):
    """只选这一个组件。Select4 的签名是 (Append, Callout, SelectData)。"""
    try:
        doc.ClearSelection2(True)
    except Exception:  # noqa: BLE001
        pass
    for call in (lambda: comp.Select4(False, None, False),
                 lambda: comp.Select4(False, None)):
        try:
            if call():
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _snap(doc):
    """一组可比的数：体积、质量、包围盒尺寸。"""
    out = {}
    try:
        props = sw_com.mass_properties(doc)
        out["volumeMm3"] = round(props["volume_mm3"], 1)
        out["massKg"] = round(props["mass_kg"], 4)
        out["areaMm2"] = round(props["surface_area_mm2"], 1)
    except Exception as exc:  # noqa: BLE001
        out["massError"] = str(exc)
    box = sw_com.part_box_mm(doc)
    if box is not None:
        out["bboxMm"] = [round(v, 2) for v in box["size_mm"]]
    return out


# ------------------------------------------------------------ assembly

def assembly(args):
    """装配体组件账：list / insert / fix / float。"""
    sw = sw_com.connect()
    doc = _target_doc(sw, args)
    if doc is None:
        raise sw_com.SwError("NO_ACTIVE_DOC：没有活动文档；先 sw_forge_new type=assembly 或 sw_forge_open 一个 .sldasm")
    _require_assembly(doc, "装配操作")

    action = str(args.get("action") or "list").strip().lower()
    top_only = bool(args.get("top", True))

    if action in ("list", "status"):
        comps = _components(doc, top_only=top_only)
        rows = [_comp_info(c) for c in comps]
        return {
            "action": "list",
            "assembly": sw_com.doc_title(doc),
            "count": len(rows),
            "components": rows,
            "fixed": sum(1 for r in rows if r.get("fixed")),
            "suppressed": sum(1 for r in rows if r.get("suppressed")),
        }

    if action == "insert":
        path = _abs_path(_need(args, "path"))
        if not os.path.exists(path):
            raise sw_com.SwError("FILE_NOT_FOUND：%s 不存在" % path)
        # AddComponent5 的 X/Y/Z 是 SolidWorks 内部单位（米），不是 mm。
        # 2026-12-09 实测踩坑：按 mm*1000 传，组件被扔到 50 公里外，
        # 干涉检查自然报 0，看起来像"算法不灵"。
        x = float(args.get("x") or 0.0) / MM
        y = float(args.get("y") or 0.0) / MM
        z = float(args.get("z") or 0.0) / MM
        config = str(args.get("config") or "")
        # AddComponent5 只对"本次会话已加载过"的文件有效：文件在磁盘上但没被 SW
        # 打开时，它静默返回 None、一个组件都不插；AddComponent 则返回 False。
        # 2026-12-10 实测（同一份 100×100×20 零件：未打开→None/count 0；
        # 先 open 再插→成功 count 1）。所以插入前先静默载入，插完把活动文档
        # 拉回装配、关掉自己开的那份。
        loaded, opened_now = _ensure_loaded(sw, path)
        if loaded is None:
            raise sw_com.SwError("OPEN_FAILED：SW 载入 %s 失败，无法插入" % path)
        try:
            comp = _insert(doc, path, x, y, z, config)
        finally:
            if opened_now:
                try:
                    sw_com.close_document(sw, loaded, discard=True)
                except Exception:  # noqa: BLE001
                    pass
            # 插入会把活动文档切到刚载入的零件上，拉回装配再返回
            try:
                sw_com._activate_doc(doc)
            except Exception:  # noqa: BLE001
                pass
        if comp is None:
            raise sw_com.SwError("COM_ERROR：插入 %s 失败（AddComponent5 与 InsertComponents2 都没返回组件）" % path)
        # 刚插入的那个对象 GetPathName 可能是空的（对象还没完全绑定），
        # 从组件列表里按名字重取一次，保证返回的 path/config 是真的。
        fresh = comp
        for candidate in _components(doc, top_only=top_only):
            if _comp_name(candidate) == _comp_name(comp):
                fresh = candidate
                break
        info = _comp_info(fresh)
        # 位置以读回来的变换为准，不回显请求值：AddComponent5 的定位会被
        # SW 的自动对齐修正（实测传 0 却落在 -质心 处），回显请求值等于撒谎。
        actual = _comp_position(fresh)
        info["atMm"] = actual
        info["requestedMm"] = [round(x * MM, 2), round(y * MM, 2), round(z * MM, 2)]
        if actual is None:
            info["positionNote"] = "读不到组件变换，位置未知；请在 SolidWorks 里确认"
        return {
            "action": "insert",
            "component": info,
            "count": len(_components(doc, top_only=top_only)),
        }

    if action in ("fix", "float"):
        wanted = args.get("components")
        comps = _components(doc, top_only=top_only)
        if wanted:
            if isinstance(wanted, str):
                wanted = [wanted]
            hits, missing = _match_component(comps, wanted)
            if missing:
                raise sw_com.SwError(
                    "BAD_REQUEST：找不到组件 %s（当前：%s）"
                    % (", ".join(missing), ", ".join(_comp_name(c) for c in comps) or "无")
                )
        else:
            hits = comps
        done, skipped = [], []
        for comp in hits:
            if not _select_one(doc, comp):
                skipped.append({"name": _comp_name(comp), "why": "选不中"})
                continue
            try:
                if action == "fix":
                    doc.FixComponent()
                else:
                    doc.UnfixComponent()
                done.append(_comp_name(comp))
            except Exception as exc:  # noqa: BLE001
                skipped.append({"name": _comp_name(comp), "why": "%s: %s" % (type(exc).__name__, exc)})
        try:
            doc.ClearSelection2(True)
        except Exception:  # noqa: BLE001
            pass
        return {
            "action": action,
            "changed": done,
            "skipped": skipped,
            "count": len(done),
        }

    raise sw_com.SwError(
        "BAD_REQUEST：action=%s 不认识（可选 list / insert / fix / float；配合 mate 暂未提供）" % action
    )


def _ensure_loaded(sw, path):
    """确保 path 已在 SW 会话里加载。返回 (doc 或 None, 是否由本次打开)。"""
    low = path.lower()
    for d in sw_com.open_documents(sw):
        try:
            if str(sw_com.doc_path(d) or "").lower() == low:
                return d, False
        except Exception:  # noqa: BLE001
            continue
    if low.endswith(".sldprt"):
        doc_type = sw_com.SW_DOC_PART
    elif low.endswith(".sldasm"):
        doc_type = sw_com.SW_DOC_ASSEMBLY
    else:
        return None, False
    errs = sw_com._byref_int(0)
    warns = sw_com._byref_int(0)
    try:
        # 1 = swOpenDocOptions_Silent：不弹窗、不改当前活动文档的视觉焦点
        doc = sw.OpenDoc6(path, doc_type, 1, "", errs, warns)
    except Exception as exc:  # noqa: BLE001
        log("OpenDoc6 载入 %s 失败：%s: %s" % (path, type(exc).__name__, exc))
        return None, False
    return doc, bool(doc is not None)


def _insert(doc, path, x, y, z, config):
    """插入已有零件/子装配。AddComponent5 是 2013 以后的正式接口。"""
    try:
        comp = doc.AddComponent5(path, 0, config, False, "", x, y, z)
        if comp is not None:
            return comp
    except Exception as exc:  # noqa: BLE001
        log("AddComponent5 失败（%s: %s），退 InsertComponents2" % (type(exc).__name__, exc))
    try:
        ok = doc.InsertComponents2(path, x, y, z)
        if ok:
            comps = _components(doc, top_only=True)
            for comp in comps:
                try:
                    if str(comp.GetPathName() or "").lower() == path.lower():
                        return comp
                except Exception:  # noqa: BLE001
                    continue
    except Exception as exc:  # noqa: BLE001
        log("InsertComponents2 也失败：%s: %s" % (type(exc).__name__, exc))
    return None


# ------------------------------------------------------------ interference

def _interferences(mgr):
    """取干涉结果。

    late-bound 下 `mgr.GetInterferences` 会被解析成属性并返回 None，
    所以三种方式都试：调用式、属性式、按 dispid 直接 Invoke。
    """
    ole = getattr(mgr, "_oleobj_", None)
    calls = [lambda: mgr.GetInterferences(), lambda: mgr.GetInterferences]
    if ole is not None:
        calls.append(lambda: ole.Invoke(1, 0, pythoncom.DISPATCH_METHOD, True))
    for call in calls:
        try:
            value = call()
        except Exception:  # noqa: BLE001
            continue
        if value is None:
            continue
        try:
            return list(value)
        except TypeError:
            return [value]
    return None


def _interference_count(mgr):
    """干涉个数（dispid 2）。取不到返回 None。"""
    ole = getattr(mgr, "_oleobj_", None)
    if ole is None:
        return None
    try:
        return int(ole.Invoke(2, 0, pythoncom.DISPATCH_PROPERTYGET, True))
    except Exception:  # noqa: BLE001
        return None


def interference(args):
    """干涉检查：返回重叠组件对与重叠体积（mm³）。"""
    sw = sw_com.connect()
    doc = _target_doc(sw, args)
    if doc is None:
        raise sw_com.SwError("NO_ACTIVE_DOC：没有活动文档")
    _require_assembly(doc, "干涉检查")

    try:
        mgr = sw_com._value(doc, "InterferenceDetectionManager")
    except Exception as exc:  # noqa: BLE001
        raise sw_com.SwError("COM_NULL：取不到 InterferenceDetectionManager（%s: %s）" % (type(exc).__name__, exc))
    if mgr is None:
        raise sw_com.SwError("COM_NULL：InterferenceDetectionManager 为空（装配文档才提供）")

    # 选项按名字设，设不上的忽略：不同版本属性集合有差异，不能让一项失败拖垮整次检查
    options = {
        "TreatCoincidenceAsInterference": bool(args.get("coincident", False)),
        "IncludeMultibodyPartInterferences": True,
        "MakeInterferenceVolumes": False,
        "ShowOnlyInterferencesInSelectedComponents": False,
    }
    applied, ignored = [], []
    for name, value in options.items():
        try:
            setattr(mgr, name, value)
            applied.append(name)
        except Exception:  # noqa: BLE001
            ignored.append(name)

    started = time.perf_counter()
    try:
        raw = _interferences(mgr)
    except Exception as exc:  # noqa: BLE001
        raise sw_com.SwError("COM_ERROR：干涉检查失败（%s: %s）" % (type(exc).__name__, exc))
    elapsed = time.perf_counter() - started

    if raw is None:
        # 拿不到结果数组时，用计数兜底：0 就是真的没有干涉，
        # 大于 0 说明有货但取不到详情，如实报，别假装"无干涉"。
        count = _interference_count(mgr)
        if count == 0:
            raw = []
        else:
            raise sw_com.SwError(
                "COM_NULL：干涉检测报 %s 处重叠，但取不到详情数组（late-bound 下 GetInterferences 返回空）"
                % count
            )

    rows = []
    limit = int(args.get("limit") or 200)
    for item in (raw or []):
        if len(rows) >= limit:
            break
        row = {}
        try:
            row["volumeMm3"] = round(float(sw_com._value(item, "Volume")) * 1e9, 3)
        except Exception:  # noqa: BLE001
            row["volumeMm3"] = None
        names = []
        try:
            comps = item.GetComponents2()
        except Exception:  # noqa: BLE001
            try:
                comps = item.GetComponents()
            except Exception:  # noqa: BLE001
                comps = None
        for comp in (comps or []):
            names.append(_comp_name(comp))
        row["components"] = names
        rows.append(row)

    total = 0.0
    for row in rows:
        total += row.get("volumeMm3") or 0.0

    return {
        "assembly": sw_com.doc_title(doc),
        "pairs": rows,
        "count": len(rows),
        "totalVolumeMm3": round(total, 3),
        "seconds": round(elapsed, 2),
        "optionsApplied": applied,
        "optionsIgnored": ignored,
        "verdict": "无干涉" if not rows else "有 %d 处干涉" % len(rows),
    }


# ------------------------------------------------------------ bom

def bom(args):
    """物料明细：按"文件+配置"聚合数量，附带固定/压缩状态。"""
    sw = sw_com.connect()
    doc = _target_doc(sw, args)
    if doc is None:
        raise sw_com.SwError("NO_ACTIVE_DOC：没有活动文档")
    _require_assembly(doc, "BOM")
    top_only = bool(args.get("top", True))
    group_by = str(args.get("group_by") or "file").strip().lower()
    if group_by not in ("file", "config"):
        raise sw_com.SwError("BAD_REQUEST：group_by 只能是 file 或 config")

    comps = _components(doc, top_only=top_only)
    index, rows = {}, []
    for comp in comps:
        info = _comp_info(comp)
        if info.get("suppressed"):
            continue
        key = (info["path"] or info["name"], info["config"] if group_by == "config" else "")
        if key not in index:
            index[key] = {
                "path": info["path"],
                "file": os.path.basename(info["path"]) if info["path"] else info["name"],
                "config": info["config"],
                "qty": 0,
                "fixed": 0,
            }
            rows.append(index[key])
        index[key]["qty"] += 1
        if info.get("fixed"):
            index[key]["fixed"] += 1

    return {
        "assembly": sw_com.doc_title(doc),
        "groupBy": group_by,
        "itemCount": len(rows),
        "instanceCount": sum(r["qty"] for r in rows),
        "items": rows,
        "note": "压缩的组件不计入；quantity 是实例数，不是不同文件数。",
    }


# ------------------------------------------------------------ study

def _param(doc, full_name):
    """按 FullName 取尺寸参数。FullName 形如 D1@Sketch1 / D2@凸台-拉伸1。"""
    name = str(full_name or "").strip()
    if not name:
        raise sw_com.SwError("BAD_REQUEST：尺寸名不能为空")
    for call in (lambda: doc.Parameter(name), lambda: doc.GetParameter(name)):
        try:
            param = call()
        except Exception:  # noqa: BLE001
            param = None
        if param is not None:
            return param
    raise sw_com.SwError(
        "BAD_REQUEST：找不到尺寸 %s（先用 sw_param_list 取全名，中文模板里是 D1@草图1 这种写法）" % name
    )


def study(args):
    """参数扫描：每个变体设一组尺寸、重建、读体积/包围盒，最后恢复原值。"""
    sw = sw_com.connect()
    doc = _target_doc(sw, args)
    if doc is None:
        raise sw_com.SwError("NO_ACTIVE_DOC：没有活动文档")

    variants = args.get("variants")
    if not isinstance(variants, list) or not variants:
        raise sw_com.SwError(
            'BAD_REQUEST：variants 至少要有一个，形如 [{"label":"t=10","dims":{"D1@Sketch1":10}}]'
        )
    if len(variants) > 50:
        raise sw_com.SwError("BAD_REQUEST：variants 最多 50 个（收到 %d）" % len(variants))

    restore = args.get("restore", True) is not False
    originals = {}
    rows = []
    started_all = time.perf_counter()

    for index, variant in enumerate(variants):
        if not isinstance(variant, dict):
            raise sw_com.SwError("BAD_REQUEST：第 %d 个变体不是对象" % (index + 1))
        dims = variant.get("dims")
        if not isinstance(dims, dict) or not dims:
            raise sw_com.SwError("BAD_REQUEST：第 %d 个变体缺少 dims（尺寸全名 → mm 值）" % (index + 1))
        label = str(variant.get("label") or ("变体%d" % (index + 1)))
        started = time.perf_counter()
        written = {}
        for name, value in dims.items():
            param = _param(doc, name)
            if name not in originals:
                try:
                    originals[name] = float(param.SystemValue)
                except Exception:  # noqa: BLE001
                    originals[name] = None
            param.SystemValue = float(value) / MM
            try:
                written[name] = round(float(param.SystemValue) * MM, 4)
            except Exception:  # noqa: BLE001
                written[name] = None
        rebuild_ok = sw_com.rebuild(doc)
        snap = _snap(doc)
        rows.append({
            "label": label,
            "dims": written,
            "rebuild": rebuild_ok,
            "seconds": round(time.perf_counter() - started, 2),
            **snap,
        })

    restored = None
    if restore:
        for name, value in originals.items():
            if value is None:
                continue
            try:
                _param(doc, name).SystemValue = value
            except Exception as exc:  # noqa: BLE001
                log("恢复 %s 失败：%s" % (name, exc))
        sw_com.rebuild(doc)
        restored = _snap(doc)

    return {
        "document": sw_com.doc_title(doc),
        "variants": rows,
        "count": len(rows),
        "seconds": round(time.perf_counter() - started_all, 2),
        "restored": restored,
        "note": "每个变体的 dims 是写的值；恢复后的 volumeMm3 应与扫描前一致，对不上就是没恢复干净。",
    }


OPS = {
    "assembly": assembly,
    "interference": interference,
    "bom": bom,
    "study": study,
}

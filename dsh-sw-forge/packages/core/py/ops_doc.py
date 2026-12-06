# -*- coding: utf-8 -*-
"""
文档与 IO：核心包的九个 op。

  status   看 SW 在不在、当前文档是谁
  new      新建零件 / 装配 / 工程图
  open     打开已有文件
  census   只读清点：文档数、空壳、未保存、按类型分布（守卫的现状面板）
  build    草图 + 拉伸 + 切除（一次调用多步）
  inspect  质量属性、包围盒、特征树
  save     保存（已命名文档原地存；给路径就另存）
  export   导出 STL / STEP / PDF
  view     截图（SaveBMP，不用开着窗口）

底层几何调用来自 sw_com.py——那是 dsh-sw-drawing 里已经跑通、踩平过坑的一层，
原样拿过来用，不重写。

约定：本文件只是"操作表"的一格。forge_server.py 扫到 ops_*.py 会自动合并 OPS，
所以新增一个包只需要往自己的 py/ 里丢一个 ops_<域>.py，不用改主循环。
"""

import os
import platform

import sw_com
from sw_forge_runtime import _sw, _target_doc, _need, _abs_path, _extension_save_as, _doc_census, log
import sw_forge_runtime

OPS = {}


def op(cls=None):
    """注册装饰器。写 OPS["x"] = f 也行，这个只是顺手。"""
    def wrap(func):
        OPS[func.__name__[3:] if func.__name__.startswith("op_") else func.__name__] = func
        return func
    if callable(cls):
        return wrap(cls)
    return wrap


@op
def status(args):
    """链路 + SolidWorks 状态。"""
    st = sw_com.get_status()
    data = {
        "bridge": "ok",
        "python": platform.python_version(),
        "sw": "运行中" if st.running else "未连接",
    }
    if st.document:
        data["document"] = st.document
    if st.error:
        data["notes"] = st.error
    return data


def _solid_count(doc):
    """实体数。拿不到时返回 -1，调用方按"不是空壳"处理。"""
    for call in (lambda: doc.GetBodies2(0, False),
                 lambda: doc.Extension.GetBodies2(0, False)):
        try:
            r = call()
            return 0 if r is None else len(list(r))
        except Exception:  # noqa: BLE001
            continue
    return -1


@op
def new(args):
    sw = _sw(args)
    kind = str(args.get("type") or "part").strip().lower()

    # 护栏：agent 循环里反复调 new 会在 SW 里堆出一排"零件N"空壳，关都关不完。
    # 当前文档若正是同类型、未保存、无实体的空壳，直接复用；要强制新建传 force=true。
    if not bool(args.get("force", False)):
        want = {"part": sw_com.SW_DOC_PART,
                "assembly": sw_com.SW_DOC_ASSEMBLY,
                "drawing": sw_com.SW_DOC_DRAWING}.get(kind)
        cur = getattr(sw, "ActiveDoc", None)
        if (want is not None and cur is not None
                and not sw_com.doc_path(cur)
                and sw_com._doc_type(cur) == want
                and _solid_count(cur) == 0):
            sw_com._clear_selection(cur)
            return {
                "ok": True,
                "reused": True,
                "kind": kind,
                "title": sw_com.doc_title(cur),
                "path": "",
                "type": sw_com.DOC_TYPE_NAMES.get(want, "未知"),
                "untitled": True,
                "note": "复用当前空白文档；要强制再建一个传 force=true",
            }

    return sw_com.new_document(sw, kind=kind, template=str(args.get("template") or ""))


@op
def open(args):
    path = _abs_path(_need(args, "path"))
    if not os.path.isfile(path):
        raise sw_com.SwError("FILE_NOT_FOUND：文件不存在 %s" % path)

    ext = os.path.splitext(path)[1].lower()
    doc_type = {".sldprt": sw_com.SW_DOC_PART,
                ".sldasm": sw_com.SW_DOC_ASSEMBLY,
                ".slddrw": sw_com.SW_DOC_DRAWING}.get(ext)
    if doc_type is None:
        raise sw_com.SwError("BAD_REQUEST：只支持 .sldprt / .sldasm / .slddrw，收到 %s" % ext)

    sw = _sw(args)
    readonly = bool(args.get("readOnly", True))
    lightweight = bool(args.get("lightweight", False))
    # swOpenDocOptions_Silent=1, _ReadOnly=2, _LoadLightweight=32
    options = 1 | (2 if readonly else 0)
    if lightweight:
        options |= 32
    errs = sw_com._byref_int(0)
    warns = sw_com._byref_int(0)
    # OpenDoc6 的签名是 6 个参数：FileName, Type, Options, Configuration, Errors, Warnings。
    # 漏掉 Configuration 会让 pywin32 报 "非选择性的参数"(-2147352561)。
    doc = sw.OpenDoc6(path, doc_type, options, "", errs, warns)

    if doc is None:
        raise sw_com.SwError(
            "OPEN_FAILED：SW 打不开 %s（错误码 %s，警告码 %s）"
            % (path, getattr(errs, "value", "?"), getattr(warns, "value", "?"))
        )

    # OpenDoc6 对已打开的文档只返回、不激活——活动文档留在原地，
    # 后续 build/export 会静默打到别的文档上（调用方"open 就是切过去"的直觉）。
    # 显式激活一次，把这类"导出到隔壁文档"的坑堵死。
    activated = False
    try:
        cur = sw_com._value(sw, "ActiveDoc")
        if cur is not None and not sw_com.same_document(cur, doc):
            sw_com._value(sw, "ActivateDoc3", doc, 0)
            activated = True
    except Exception:  # noqa: BLE001
        pass

    return {
        "ok": True,
        "path": path,
        "title": sw_com.doc_title(doc),
        "type": sw_com.DOC_TYPE_NAMES.get(doc_type, "未知"),
        "readOnly": readonly,
        "lightweight": lightweight,
        "activated": activated,
    }


@op
def census(args):
    """只读清点：文档预算守卫的现状面板。不出判定、不阻断。

    返回三个口径（total / blanks / unsaved）、空壳清单（标题加创建序号）、
    有实体未保存的清单、按类型分布，以及最近一次 op 的耗时——
    看 agent 是在空转还是在正常批量生产，比看错误码直观。
    """
    sw = _sw(args)
    data = _doc_census(sw)
    data["lastOp"] = {
        "op": sw_forge_runtime.LAST_OP["op"],
        "durationMs": sw_forge_runtime.LAST_OP["duration_ms"],
    }
    return data


@op
def build(args):
    sw = _sw(args)
    doc = _target_doc(sw, args)
    steps = args.get("steps") or []
    return sw_com.build(doc, steps, atomic=bool(args.get("atomic", True)))


@op
def inspect(args):
    sw = _sw(args)
    doc = _target_doc(sw, args)
    data = {
        "ok": True,
        "doc": sw_com.doc_title(doc),
        "path": sw_com.doc_path(doc),
        "type": sw_com.DOC_TYPE_NAMES.get(sw_com._doc_type(doc), "未知"),
    }
    try:
        data.update(sw_com.geometry_snapshot(doc))
    except Exception as exc:  # noqa: BLE001
        log("geometry_snapshot 失败: %s" % exc)
        data["geometryError"] = str(exc)
    if args.get("features", True):
        try:
            data["features"] = sw_com.list_features(doc)
        except Exception as exc:  # noqa: BLE001
            data["featuresError"] = str(exc)
    return data


@op
def save(args):
    """没给 path：原地保存（Save2）。给了 path：另存（Extension.SaveAs）。"""
    sw = _sw(args)
    doc = _target_doc(sw, args)
    path = str(args.get("path") or "").strip()

    if not path:
        current = sw_com.doc_path(doc)
        if not current:
            raise sw_com.SwError(
                "BAD_REQUEST：这是新建还没命名过的文档，必须给 path 才能保存"
            )
        ok = bool(sw_com._value(doc, "Save2", int(args.get("options", 0))))
        if not ok:
            raise sw_com.SwError("SAVE_FAILED：SW 拒绝保存 %s" % current)
        return {"ok": True, "path": current, "bytes": os.path.getsize(current)}

    target = _abs_path(path)
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    if os.path.exists(target) and not bool(args.get("overwrite", False)):
        raise sw_com.SwError("FILE_EXISTS：目标已存在 %s（要覆盖请传 overwrite=true）" % target)
    result = _extension_save_as(doc, target)
    if not result["ok"]:
        raise sw_com.SwError(
            "SAVE_FAILED：另存失败 %s（错误 %s / 警告 %s）"
            % (target, result.get("errors"), result.get("warnings"))
        )
    return {"ok": True, "path": target, "bytes": result["bytes"]}


@op
def export(args):
    """导出 STL / STEP / PDF。只写目标文件，不动源文件。"""
    sw = _sw(args)
    doc = _target_doc(sw, args)
    path = _abs_path(_need(args, "path"))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if os.path.exists(path) and not bool(args.get("overwrite", False)):
        raise sw_com.SwError("FILE_EXISTS：目标已存在 %s（要覆盖请传 overwrite=true）" % path)

    result = _extension_save_as(doc, path)
    if not result["ok"]:
        raise sw_com.SwError(
            "EXPORT_FAILED：导出失败 %s（错误 %s / 警告 %s）"
            % (path, result.get("errors"), result.get("warnings"))
        )
    return {
        "ok": True,
        "path": path,
        "bytes": result["bytes"],
        "format": os.path.splitext(path)[1].lower().lstrip("."),
    }


@op
def view(args):
    """
    截图走 SaveBMP：不需要 SW 窗口可见，比抓屏稳，也不会把别的窗口截进来。
    返回的是 Windows 侧本地路径，Node 那边负责往里拷。
    """
    sw = _sw(args)
    doc = _target_doc(sw, args)
    path = _abs_path(_need(args, "path"))
    width = int(args.get("width") or 1400)
    height = int(args.get("height") or 900)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError as exc:
            raise sw_com.SwError("FILE_LOCKED：截图目标删不掉 %s（%s）" % (path, exc))

    ok = bool(sw_com._value(doc, "SaveBMP", path, width, height))
    if not ok or not os.path.exists(path):
        raise sw_com.SwError("VIEW_FAILED：SaveBMP 没写出图片（%s）" % path)
    return {"ok": True, "path": path, "bytes": os.path.getsize(path), "width": width, "height": height}
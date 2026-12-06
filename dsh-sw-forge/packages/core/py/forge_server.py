# -*- coding: utf-8 -*-
"""
forge_server —— dsh-sw-forge 系列唯一的 Python 半边。

一行 JSON 进，一行 JSON 出。stdout 只许出现 JSON，调试信息一律走 stderr
（这条规矩破一次，Node 那边就解析崩一次）。

拆包之后这个文件退成三件事：
  1. 起进程、读行、派发、把结果写成一行 JSON
  2. 提供所有 op 共用的辅助（_sw / _target_doc / _need / _abs_path / _extension_save_as）
  3. 自动发现各包丢进来的 ops_*.py，合并成一张操作表

操作表怎么来的：
  - 本文件旁边的 ops_*.py（核心包自己的 ops_doc.py）
  - 环境变量 SW_FORGE_OP_PATH 里各目录的 ops_*.py（功能包，分号分隔）

功能包要加操作，只需要往自己的 py/ 里丢一个 ops_<域>.py，导出 OPS 字典，
然后在自己包的 index.js 里 addOpsDir(__dirname/py)。主循环不用改。

为什么只有一个进程：SolidWorks 单实例，"当前选中的面/边"是全局状态。
多个进程各连一次，一个包刚选好的面会被另一个包覆盖，圆角就加到错的边上。
"""

import glob
import importlib.util
import json
import os
import platform
import re
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# 必须在 import sw_com 之前设：那边读的是模块级常量。
# 这个安装路径不是标准位置（不在 Program Files），猜不出来就写死。
os.environ.setdefault("SW_EXE", r"D:\solidworks2024\SOLIDWORKS\SLDWORKS.exe")

import sw_com  # noqa: E402

VERSION = "0.2.0"


def log(text):
    """诊断信息一律走 stderr。"""
    print(text, file=sys.stderr, flush=True)


# ------------------------------------------------------------ 共用辅助
# 这些被各包的 ops_*.py 通过 `from sw_forge_runtime import ...` 拿到，
# 功能包不必各自复制一份，行为也不会漂。

def _sw(args):
    """连上正在运行的 SolidWorks。launch=True 时由调用方明确要求才启动它。"""
    return sw_com.connect(launch=bool(args.get("launch", False)))


def _target_doc(sw, args):
    """取目标文档。给了 doc 参数就切过去，否则用当前活动的。"""
    name = str(args.get("doc") or "").strip()
    if name:
        sw_com.focus_doc(sw, name)
    return sw_com.active_doc(sw)


def _need(args, key):
    value = args.get(key)
    if value in (None, ""):
        raise sw_com.SwError("BAD_REQUEST：缺少参数 %s" % key)
    return value


def _abs_path(path):
    return os.path.abspath(os.path.expanduser(str(path)))


def _extension_save_as(doc, target):
    """
    ModelDocExtension.SaveAs(Name, Version=0, Options=1(Silent), ExportData, Errors, Warnings)

    Errors/Warnings 必须是 byref 的 I4，传普通 int 会 DISP_E_TYPEMISMATCH；
    ExportData 传空 DISPATCH，让 SW 按扩展名自己挑导出器。
    """
    try:
        import pythoncom
        from win32com.client import VARIANT
    except Exception as exc:  # noqa: BLE001
        raise sw_com.SwError("COM_ERROR：缺 pywin32（%s）" % exc)

    # 如果目标就是当前文档自己的文件，不要先 os.remove：SW 占着这个句柄，
    # 删必然 WinError 32；而且 SaveAs 同名本来就是覆盖语义，让 SW 自己做。
    try:
        current = sw_com.doc_path(doc)
    except Exception:  # noqa: BLE001
        current = ""
    same_file = bool(current) and os.path.normcase(os.path.abspath(current)) == os.path.normcase(target)
    if os.path.exists(target) and not same_file:
        try:
            os.remove(target)
        except OSError as exc:
            raise sw_com.SwError("FILE_LOCKED：目标文件删不掉 %s（%s）" % (target, exc))

    errs = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    warns = VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
    null = VARIANT(pythoncom.VT_DISPATCH, None)

    try:
        ok = doc.Extension.SaveAs(target, 0, 1, null, errs, warns)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc), "errors": None, "warnings": None, "bytes": 0}

    return {
        "ok": bool(ok) and os.path.exists(target),
        "path": target,
        "bytes": os.path.getsize(target) if os.path.exists(target) else 0,
        "errors": int(errs.value) if hasattr(errs, "value") else None,
        "warnings": int(warns.value) if hasattr(warns, "value") else None,
    }


# 让 ops_*.py 能 `from sw_forge_runtime import log, _sw, ...`
# 必须在 load_ops 之前完成。
sys.modules.setdefault("sw_forge_runtime", sys.modules[__name__])


# ------------------------------------------------------------ 文档预算守卫
# 现象：agent 循环里反复调 new，SW 里堆出一排"零件N"空壳（实测 9→41）；
# open 装配又连带载入全部子件（OpenDoc6 的正常语义）。两件事都会把
# 文档数顶上去，而循环中的 agent 不会主动自查——所以守卫放在 op 派发
# 之前，无条件执行，只拦 new / open 两个会加文档的 op。
#
# 口径（详见 docs 里的设计方案）：
#   total   当前打开的全部文档数（含装配连带子件）
#   blanks  未保存且零实体的空壳数——最关键的指标，≥3 基本断定在空转
#   unsaved 有实体但未保存
#
# 判定两档，不做"警告放行"：blanks / total 任一越线即拒绝，返回结构化
# 错误（当前实际数、上限、怎么办）。逃生口只有 args.force 单次豁免。
# 只拒绝、不动手：不自动关文档——空壳的 GetSaveFlag 是 True，CloseDoc
# 会弹保存框把 Python 进程挂住（swDoNotPromptSaveDoc 的安全回收未验证前
# 不引入这种会卡死的动作）。

LAST_OP = {"op": None, "duration_ms": None}

DOC_BUDGET_ENV = {"total": "SW_FORGE_DOC_BUDGET", "blank": "SW_FORGE_BLANK_BUDGET"}
DOC_BUDGET_DEFAULTS = {"total": 25, "blank": 3}


def _env_budget(key):
    """阈值走环境变量，不写死。读失败或 ≤0 时退回默认值。"""
    raw = os.environ.get(DOC_BUDGET_ENV[key], "")
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return DOC_BUDGET_DEFAULTS[key]
    return value if value > 0 else DOC_BUDGET_DEFAULTS[key]


def _doc_solid_count(doc):
    """实体数。拿不到时返回 -1，调用方按"不是空壳"处理（保守口径）。"""
    for call in (lambda: doc.GetBodies2(0, False),
                 lambda: doc.Extension.GetBodies2(0, False)):
        try:
            r = call()
            return 0 if r is None else len(list(r))
        except Exception:  # noqa: BLE001
            continue
    return -1


def _creation_index(title):
    """从标题尾巴取创建序号（"零件 3" → 3）。取不到返回 None。"""
    m = re.search(r"(\d+)\s*$", title or "")
    return int(m.group(1)) if m else None


def _doc_census(sw):
    """只读清点：三个口径 + 空壳清单 + 类型分布。不改任何状态。"""
    docs = sw_com.open_documents(sw)
    blanks, unsaved, by_type = [], [], {}
    for doc in docs:
        title = sw_com.doc_title(doc)
        path = sw_com.doc_path(doc)
        dtype = sw_com.DOC_TYPE_NAMES.get(sw_com._doc_type(doc), "未知")
        by_type[dtype] = by_type.get(dtype, 0) + 1
        solids = _doc_solid_count(doc)
        if not path:
            if solids == 0:
                blanks.append({"title": title, "index": _creation_index(title), "type": dtype})
            elif solids > 0:
                unsaved.append({"title": title, "type": dtype})
    return {
        "total": len(docs),
        "blanks": len(blanks),
        "unsaved": len(unsaved),
        "byType": by_type,
        "blankDocs": blanks,
        "unsavedDocs": unsaved,
    }


def _guard_new(args):
    """new 派发前的预算检查：空壳上限 + 总数上限。"""
    sw = _sw(args)
    census = _doc_census(sw)

    blank_limit = _env_budget("blank")
    if census["blanks"] >= blank_limit:
        raise sw_com.SwError(
            "DOC_BUDGET_BLANK：未保存空壳已 %d 个（上限 %d），当前共打开 %d 个文档。"
            "先 build 或 save 当前件，或关掉不用的文档；确实要再建一个，传 force=true。"
            % (census["blanks"], blank_limit, census["total"])
        )

    total_limit = _env_budget("total")
    if census["total"] >= total_limit:
        raise sw_com.SwError(
            "DOC_BUDGET_TOTAL：打开的文档已有 %d 个（上限 %d）。"
            "先关掉不用的文档再新建；确实要再建一个，传 force=true。"
            % (census["total"], total_limit)
        )


def _guard_open(args):
    """open 派发前的预算检查：只查总数，按"打开前总数 + 1"估算。

    不按装配子件数估算——那不可控；真要省窗口由调用方显式传 lightweight。
    """
    sw = _sw(args)
    census = _doc_census(sw)

    total_limit = _env_budget("total")
    if census["total"] >= total_limit:
        raise sw_com.SwError(
            "DOC_BUDGET_TOTAL：打开的文档已有 %d 个（上限 %d），再打开还会多占窗口"
            "（装配体还会连带载入子件）。先关掉不用的文档；确实要打开，传 force=true。"
            % (census["total"], total_limit)
        )


# ------------------------------------------------------------ 操作表发现

def op_search_paths():
    """本目录 + SW_FORGE_OP_PATH 里的每个目录，去重保序。"""
    paths = [str(HERE)]
    raw = os.environ.get("SW_FORGE_OP_PATH", "")
    for piece in raw.split(os.pathsep):
        piece = piece.strip()
        if piece and piece not in paths:
            paths.append(piece)
    return paths


def load_ops():
    """扫目录、加载 ops_*.py、合并 OPS。返回 (合并表, 来源清单)。"""
    ops = {}
    sources = []
    for directory in op_search_paths():
        for filename in sorted(glob.glob(os.path.join(directory, "ops_*.py"))):
            stem = os.path.splitext(os.path.basename(filename))[0]
            mod_name = "swforge_%s" % stem
            try:
                spec = importlib.util.spec_from_file_location(mod_name, filename)
                module = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = module
                spec.loader.exec_module(module)
            except Exception as exc:  # noqa: BLE001
                # 一个包坏了不该拖垮整个桥，但必须吼出来。
                log("加载 %s 失败：%s" % (filename, exc))
                log(traceback.format_exc())
                continue

            table = getattr(module, "OPS", None)
            if not isinstance(table, dict) or not table:
                log("跳过 %s：没有导出 OPS 字典" % filename)
                continue

            clash = set(table) & set(ops)
            if clash:
                log("注意 %s 覆盖了已有 op：%s" % (filename, ", ".join(sorted(clash))))
            ops.update(table)
            sources.append((filename, len(table)))
    return ops, sources


# ------------------------------------------------------------ 主循环

def main():
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    ops, sources = load_ops()
    log("forge_server %s 已启动（Python %s），共 %d 个 op" % (VERSION, platform.python_version(), len(ops)))
    for filename, count in sources:
        log("  + %s（%d 个）" % (filename, count))

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        try:
            req = json.loads(line)
        except Exception as exc:  # noqa: BLE001
            log("收到的不是 JSON: %s" % exc)
            continue

        req_id = req.get("id")
        op = req.get("op")
        args = req.get("args") or {}
        handler = ops.get(op)

        if handler is None:
            reply = {"id": req_id, "ok": False, "code": "UNKNOWN_OP",
                     "message": "没有这个操作：%s（可用：%s）" % (op, ", ".join(sorted(ops)))}
        else:
            # 文档预算守卫：放在派发之前，无条件执行。循环中的 agent 不会
            # 主动调检查工具，所以不能做成"等人来调"的 op。force=true 单次豁免。
            # 必须在 try 里：守卫的 SwError 也要转成结构化错误回包，
            # 否则进程直接被炸穿（真机实测过）。
            started = time.perf_counter()
            try:
                if op in ("new", "open") and not bool(args.get("force", False)):
                    if op == "new":
                        _guard_new(args)
                    else:
                        _guard_open(args)
                reply = {"id": req_id, "ok": True, "data": handler(args)}
            except sw_com.SwError as exc:
                # SwError 的消息自带 "CODE：说明" 前缀，拆开透传
                text = str(exc)
                code, _, message = text.partition("：")
                reply = {"id": req_id, "ok": False, "code": code or "SW_ERROR", "message": message or text}
            except Exception as exc:  # noqa: BLE001
                log(traceback.format_exc())
                reply = {"id": req_id, "ok": False, "code": "PY_ERROR",
                         "message": "%s: %s" % (type(exc).__name__, exc)}
            LAST_OP["op"] = op
            LAST_OP["duration_ms"] = int((time.perf_counter() - started) * 1000)

        sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
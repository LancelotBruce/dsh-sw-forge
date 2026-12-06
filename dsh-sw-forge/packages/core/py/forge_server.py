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
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# 必须在 import sw_com 之前设：那边读的是模块级常量。
# 这个安装路径不是标准位置（不在 Program Files），猜不出来就写死。
os.environ.setdefault("SW_EXE", r"D:\solidworks2024\SOLIDWORKS\SLDWORKS.exe")

import sw_com  # noqa: E402

VERSION = "0.1.0"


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
            try:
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

        sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
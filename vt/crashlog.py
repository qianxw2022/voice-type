# -*- coding: utf-8 -*-
"""崩溃黑匣子（2026-12-17）：把一切"无声闪退"变成有据可查。

背景：GUI 窗口版 exe 的 stderr 虽已重定向 vt.log，但
  1) Qt slot 里冒泡的 Python 异常可能在到达 excepthook 前终止事件循环；
  2) 原生崩溃（access violation/abort）不产生 Python traceback，Windows 事件
     日志与 WER 也未必记录 —— 进程直接消失，vt.log 毫无线索。
本模块三层兜底，全部追加写入 logs/ 目录：
  - crash_python.log：未捕获 Python 异常（主线程 excepthook + 后台线程
    threading.excepthook），带时间戳；
  - crash_native.log：faulthandler 接管原生致命信号（SIGSEGV/SIGABRT/
    access violation），打印 C 层 Python 栈（all_threads）；
  - 同步往 sys.stderr（=vt.log）补一条摘要，与常规日志时间轴对齐。
"""
import faulthandler
import os
import sys
import threading
import time
import traceback

_installed = False


def _append(path, text):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)
            f.flush()
    except Exception:
        pass


def _hook(exc_type, exc_value, exc_tb):
    """sys.excepthook / threading.excepthook 共用：双写黑匣子 + vt.log。"""
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    where = "main" if threading.current_thread() is threading.main_thread() \
        else f"thread:{threading.current_thread().name}"
    body = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    logs_dir = os.path.dirname(os.path.abspath(sys.stderr.name)) \
        if getattr(sys.stderr, "name", None) else None
    # 1) 独立黑匣子（与 vt.log 同目录）
    if logs_dir:
        _append(os.path.join(logs_dir, "crash_python.log"),
                f"\n===== {stamp} [{where}] UNCAUGHT {exc_type.__name__}: "
                f"{exc_value} =====\n{body}")
    # 2) vt.log（sys.stderr 通常已重定向）——摘要 + 完整栈
    try:
        print(f"[crash] {stamp} 未捕获异常({where}): "
              f"{exc_type.__name__}: {exc_value}", flush=True)
        traceback.print_exception(exc_type, exc_value, exc_tb, file=sys.stderr)
        sys.stderr.flush()
    except Exception:
        pass


def install():
    """装上黑匣子（幂等）。在 main.py 重定向 stdout/stderr 之后调用。"""
    global _installed
    if _installed:
        return
    _installed = True
    # Python 未捕获异常（主线程：Qt slot 冒泡、app.exec 返回前的异常）
    sys.excepthook = _hook
    # 后台线程未捕获异常（默认只打到 stderr 且不进 excepthook）
    threading.excepthook = lambda a: _hook(a.exc_type, a.exc_value, a.exc_traceback)
    # 原生崩溃栈（Windows: access violation / abort → faulthandler 异常处理器）
    try:
        logs_dir = os.path.dirname(os.path.abspath(sys.stderr.name)) \
            if getattr(sys.stderr, "name", None) else None
        if logs_dir:
            fh = open(os.path.join(logs_dir, "crash_native.log"),
                      "a", encoding="utf-8", buffering=1)
            faulthandler.enable(file=fh, all_threads=True)
            print("[crashlog] 黑匣子已就位（excepthook + faulthandler）", flush=True)
    except Exception as e:
        print(f"[crashlog] faulthandler 启用失败: {e}", flush=True)

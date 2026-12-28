# -*- coding: utf-8 -*-
"""单实例保护：确保 voice_type 全局只运行一个实例。

背景（2026-11-19 定位"严重的字符重复"）：日志铁证曾有两个实例同时运行——
同一份 logs/vt.log 里启动日志成对出现（[asr] 加载模型 ×2、[engine] 引擎启动
完成 ×2），第二个实例抢 8090 端口失败（Errno 10048）却继续存活。两实例各自
注册了全局热键 F3，按一次键两份同时听写、同时注入 → 用户口述一遍，屏幕上
出现整句多遍。

双实例的来源：安装器 [Run] 与 pbbmonh 守护（interval=5s、start_cooldown=0）
在安装/更新窗口期各拉起一个；更新器 helper 也可能多拉；旧版本程序本身
没有单实例检查。

两道防线（顺序关键）：
  1) 先抢锁 —— 抢不到说明已有**新版**实例在启动竞态中先拿到，本实例直接退出
     （此时绝不能清场，否则会把刚拿到锁的对方杀掉）
  2) 拿到锁后再清场 —— 枚举所有 voice_type.exe，杀掉 PID != 自己的
     （旧版本没有锁检查，只靠锁挡不住已在跑的旧实例）

锁用 QLockFile：进程崩溃后锁文件残留，QLockFile 按锁文件里的 PID 判定持有者
是否存活，已死则视为陈旧自动清除，不会把程序永久卡住。
"""
import os
import subprocess

_CREATE_NO_WINDOW = 0x08000000   # subprocess 不弹黑窗


def _run(args, timeout=15):
    """静默执行外部命令，返回 stdout（失败返回空串，不抛）。"""
    try:
        r = subprocess.run(args, capture_output=True, text=True,
                           creationflags=_CREATE_NO_WINDOW, timeout=timeout)
        return r.stdout or ""
    except Exception:
        return ""


def _other_instance_pids():
    """其他 voice_type.exe 进程的 PID 列表（不含自己）。"""
    me = os.getpid()
    out = _run(["tasklist", "/FI", "IMAGENAME eq voice_type.exe",
                "/FO", "CSV", "/NH"])
    pids = []
    for line in out.splitlines():
        line = line.strip()
        if not line or '"' not in line:
            continue
        cols = [c.strip('"') for c in line.split('","')]
        # CSV 形如："voice_type.exe","1234","Console","1","67,392 K"
        if len(cols) < 2 or cols[0].lower() != "voice_type.exe":
            continue
        try:
            pid = int(cols[1])
        except ValueError:
            continue
        if pid != me:
            pids.append(pid)
    return pids


def kill_other_instances():
    """杀掉所有其他 voice_type 实例，返回被杀的 PID 列表。"""
    killed = []
    for pid in _other_instance_pids():
        _run(["taskkill", "/PID", str(pid), "/F", "/T"])
        killed.append(pid)
    if killed:
        # 给被杀实例一点时间释放 8090/麦克风/热键，避免新实例紧接着抢不到
        import time
        time.sleep(1.0)
        print(f"[single] 已终止 {len(killed)} 个重复实例: {killed}")
    return killed


def acquire():
    """抢单实例锁，返回锁对象（调用方须保持引用到程序退出）；失败返回 None。

    拿不到锁 = 已有实例在运行，调用方应直接退出。
    """
    from PySide6.QtCore import QLockFile
    from . import paths
    try:
        paths.USER_DIR.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    lock = QLockFile(str(paths.USER_DIR / "vt.lock"))
    # 只认锁文件里 PID 的存活，不按"锁文件年龄"判陈旧 —— 长跑数小时也不会掉锁；
    # PID 已死（崩溃残留）时 QLockFile 仍会自动清除，不会卡死启动。
    lock.setStaleLockTime(0)
    # 2 秒竞争窗口：两个实例同时启动时，先到者拿锁，后到者等一下再判
    if not lock.tryLock(2000):
        return None
    return lock


def _raise_existing_overlay():
    """已有实例在跑时：唤起它的浮窗（显示+置顶，不抢焦点）。

    用户双击桌面图标启动第二实例时会被单实例锁挡掉（本应退出）；
    这里先把已在运行的浮窗显示出来，让用户看到「程序其实在运行」。
    只影响当前会话（EnumWindows 枚举本会话顶层窗口），跨会话不处理。
    """
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        mypid = os.getpid()
        candidates = []  # (is_topmost, hwnd)
        EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        # 64 位进程用 GetWindowLongPtrW，32 位回退 GetWindowLongW
        _getlw = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW

        @EnumProc
        def _cb(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value and pid.value != mypid:
                ex = _getlw(hwnd, -20)  # GWL_EXSTYLE
                candidates.append((bool(ex & 0x8), hwnd))  # WS_EX_TOPMOST=0x8（浮窗置顶）
            return True

        user32.EnumWindows(_cb, 0)
        if not candidates:
            return
        candidates.sort(key=lambda t: t[0], reverse=True)   # 优先置顶浮窗
        hwnd = candidates[0][1]
        # SW_SHOWNOACTIVATE=4：显示但不激活（不抢用户焦点）
        user32.ShowWindow(hwnd, 4)
        # HWND_TOPMOST=-1；SWP_NOSIZE|NOMOVE|NOACTIVATE=0x1|0x2|0x10
        user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
        print(f"[single] 已唤起已有实例浮窗 hwnd=0x{hwnd:X}")
    except Exception as e:
        print(f"[single] 唤起浮窗失败: {e}")


def ensure_single():
    """确保单实例：先抢锁，再清场。

    返回锁对象（须保持引用）；若已有实例在运行则返回 None，调用方应退出。
    """
    lock = acquire()
    if lock is None:
        print("[single] 检测到已有实例在运行，本实例退出")
        _raise_existing_overlay()
        return None
    # 拿到锁后再清理旧版本/残留实例（它们不检查锁，必须主动杀）
    kill_other_instances()
    return lock

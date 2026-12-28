# -*- coding: utf-8 -*-
"""文本注入：把文字输入到**光标所在窗口**（目标应用的前台窗口）。

方法：
  - paste：写剪贴板 + 模拟 Ctrl+V（最可靠，中文无需 IME 配合；参考 isay focus.rs）
  - type ：pyperclip + keyboard 模拟（备用）

焦点保障（让文字落在光标位置）：
  - 听写开始时 capture_focus() 记录前台窗口（即目标输入框所在窗口）；
  - 每次注入前 restore_focus()：若焦点被本程序（浮窗/主窗口/右键菜单）夺走，
    用 SetForegroundWindow 还给目标窗口，再发按键/粘贴。
"""
import ctypes
import os
import threading
import time
from ctypes import wintypes

import pyperclip

_user32 = ctypes.windll.user32
_k32 = ctypes.windll.kernel32
# 进程查询（拿进程名排除系统工具窗口）需正确句柄类型，否则 64 位截断
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                            wintypes.LPWSTR,
                                            ctypes.POINTER(wintypes.DWORD)]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_own_pid = os.getpid()
_target = None   # 目标窗口句柄（文字要落进去的窗口）


# ---- SendInput 按键注入（替代 keybd_event，避免污染 WH_KEYBOARD_LL 钩子）----
# 背景：keyboard 库的 press/release 用 keybd_event 发送物理级按键事件，这些事件
# **不带 LLKHF_INJECTED 标志**，会被 Windows 当作真实物理按键投递给 vt 自己的
# WH_KEYBOARD_LL 低级键盘钩子 → 注入的 ctrl/v/退格/回车流经 F3 钩子，污染
# _pressed_events 全局按键状态，并在 is_replaying 竞态窗口内吞掉真实 F3 事件 →
# 「输入一段文字后 F3 失效 + 叮咚声」（用户 2026-11-21 反馈，与 server 叮咚同源）。
# 改用 SendInput + KEYEVENTF_SCANCODE + LLKHF_INJECTED(0x10)：Windows 会把事件
# 标记为「注入」，keyboard 钩子的 low_level_keyboard_handler 里
#   flags & (LLKHF_INJECTED|0x20) == (LLKHF_INJECTED|0x20)   → 过滤（不处理）
# 于是注入事件不再流经 F3 钩子，F3 永远只收到真实物理按键。
# 用扫描码（非虚拟键码）发送，规避键盘布局差异。
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008
_LLKHF_INJECTED = 0x0010   # 同 KBDLLHOOKSTRUCT.flags 的注入标志，SendInput 亦接受
_INPUT_KEYBOARD = 1


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = (("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)))


class _INPUTUNION(ctypes.Union):
    # pad 必须 >= MOUSEINPUT 大小（28 字节 on x64）：INPUT 的 union 需容纳三种
    # 输入类型中最大者。pad 取小会让 ctypes.sizeof(_INPUT) 算错（32 而非 40），
    # SendInput 收到错误 cbSize 直接失败、静默返回 0 → 所有按键注入无效
    # （2026-11-21 实测「按 F3 完全无法输入」的真正根因）。
    _fields_ = (("ki", _KEYBDINPUT),
                ("pad", ctypes.c_byte * 28))


class _INPUT(ctypes.Structure):
    _fields_ = (("type", wintypes.DWORD),
                ("union", _INPUTUNION))


def _send_key(scan_code, key_up=False):
    """SendInput 发送一个按键（扫描码）。带 LLKHF_INJECTED，不污染键盘钩子。"""
    flags = _KEYEVENTF_SCANCODE | _LLKHF_INJECTED
    if key_up:
        flags |= _KEYEVENTF_KEYUP
    ki = _KEYBDINPUT(0, scan_code, flags, 0, None)
    inp = _INPUT(_INPUT_KEYBOARD, _INPUTUNION(ki=ki))
    _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


def _send_vk(vk, key_up=False, extended=False):
    """SendInput 发送一个按键（虚拟键码方式，供需 GetAsyncKeyState 确认的键）。

    与 _send_key（扫描码）的区别：KEYEVENTF_SCANCODE 方式 wVk=0，SendInput 事件
    不会更新 GetAsyncKeyState 的**虚拟键码**状态位——实测 _send_ctrl_v 用它按下
    Ctrl 后 GetAsyncKeyState(VK_CONTROL) 永不确认（2026-11-21 反馈「按 F3 完全
    无法输入」的根因：确认失败→回退 type→Unicode 在部分窗口失效）。
    用 wVk（虚拟键码）发送则 GetAsyncKeyState 能正确反映按下状态。同样带
    LLKHF_INJECTED，不污染键盘钩子。
    """
    flags = _LLKHF_INJECTED
    if extended:
        flags |= _KEYEVENTF_EXTENDEDKEY
    if key_up:
        flags |= _KEYEVENTF_KEYUP
    ki = _KEYBDINPUT(vk, 0, flags, 0, None)
    inp = _INPUT(_INPUT_KEYBOARD, _INPUTUNION(ki=ki))
    _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))


# 常用扫描码（Set 1 通用）
_SC_CTRL = 0x1D
_SC_V = 0x2F
_SC_ENTER = 0x1C
_SC_BACKSPACE = 0x0E
_SC_SPACE = 0x39

# SendInput Unicode 注入（替代 keyboard.write 的 type_unicode，同样带注入标志）。
_KEYEVENTF_UNICODE = 0x0004


def _send_unicode(ch):
    """SendInput 发送一个 Unicode 字符（WM_CHAR 级，不依赖键盘布局）。

    用于 type 方式注入：对任意字符（含中文）可靠；带 LLKHF_INJECTED，
    钩子里 vk==VK_PACKET 被过滤，不污染 F3。替代 keyboard.write 的
    type_unicode（后者对 \\n/\\b 走 keybd_event 会污染钩子）。
    """
    surrogates = bytearray(ch.encode("utf-16le"))
    presses = []
    releases = []
    for i in range(0, len(surrogates), 2):
        higher, lower = surrogates[i:i + 2]
        wscan = (lower << 8) + higher
        presses.append(_INPUT(_INPUT_KEYBOARD, _INPUTUNION(
            ki=_KEYBDINPUT(0, wscan, _KEYEVENTF_UNICODE | _LLKHF_INJECTED, 0, None))))
        releases.append(_INPUT(_INPUT_KEYBOARD, _INPUTUNION(
            ki=_KEYBDINPUT(0, wscan,
                           _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP | _LLKHF_INJECTED,
                           0, None))))
    inputs = presses + releases
    n = len(inputs)
    LPINPUT = _INPUT * n
    p = LPINPUT(*inputs)
    _user32.SendInput(n, p, ctypes.sizeof(_INPUT))


def _type_text(text):
    """逐字注入文本（type 方式 / 剪贴板失败回退）。

    普通字符走 SendInput Unicode；\\n→Enter 扫描码、\\b→Backspace 扫描码，
    全部带 LLKHF_INJECTED，不污染 WH_KEYBOARD_LL 钩子（F3 失效根因）。
    """
    for ch in text:
        if ch == "\n":
            _send_key(_SC_ENTER)
            _send_key(_SC_ENTER, True)
        elif ch == "\b":
            _send_key(_SC_BACKSPACE)
            _send_key(_SC_BACKSPACE, True)
        else:
            _send_unicode(ch)
        time.sleep(0.002)   # 逐字间隔，防个别应用漏收（同 keyboard.write 默认）




def _pid_of(hwnd):
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _proc_name(pid):
    """进程名（不含路径），失败返回 ''。"""
    try:
        h = _k32.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(260)
            size = wintypes.DWORD(260)
            ok = _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
            return os.path.basename(buf.value).lower() if ok else ""
        finally:
            _k32.CloseHandle(h)
    except Exception:
        return ""


def _is_tool_window(hwnd):
    """排除系统工具/辅助窗口（非文字注入目标）：MouseWithoutBorders 等
    跨机器鼠标共享工具的置顶 Helper 窗口会被 capture_focus 误记为前台
    → 文字被注进空窗口消失（用户反馈「淘宝/本机无法语音输入」根因）。"""
    pid = _pid_of(hwnd)
    if not pid:
        return False
    name = _proc_name(pid)
    return "mousewithoutborders" in name


def _is_desktop(hwnd):
    """是否桌面(Progman/WorkerW)。桌面没有真正常义焦点，跳过不记为 _target。"""
    if not hwnd:
        return True
    cls = ctypes.create_unicode_buffer(64)
    _user32.GetClassNameW(hwnd, cls, 64)
    return cls.value in ("Progman", "WorkerW")


def _is_own(hwnd):
    return (not hwnd) or _pid_of(hwnd) == _own_pid


def _is_taskbar(hwnd):
    """是否任务栏（Shell_TrayWnd 等）——不是有效的文字注入目标。"""
    if not hwnd:
        return False
    cls = ctypes.create_unicode_buffer(64)
    _user32.GetClassNameW(hwnd, cls, 64)
    return cls.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd")


# ---- RDP 窗口检测：跨 RDP 注入需加大剪贴板同步延迟 ----
# RDP 客户端（mstsc）会把 SendInput 注入的键盘事件转发给远程会话，剪贴板也经
# 重定向同步；但 A→B 的剪贴板同步是异步网络过程，本地 5ms 不够，需加大延迟，
# 否则远程会话可能粘到旧内容（2026-12-19 加）。
_RDP_WINDOW_CLASSES = {
    "tscshellcontainerclass",
    "tscshellviewhostclass",
    "cbaserdpcontrol",
    "tscdesktop",
    "tscvirtualdesktop",
    "rdpclient",
    "rdpclientwindow",
}


def _class_name(hwnd):
    if not hwnd:
        return ""
    cls = ctypes.create_unicode_buffer(128)
    _user32.GetClassNameW(hwnd, cls, 128)
    return cls.value.lower()


def _is_rdp_window(hwnd):
    """是否 RDP 客户端（mstsc）窗口：目标自身/根窗口类属于 RDP 系列，或进程为 mstsc。

    用于判断「注入目标是远程会话」——此时 Ctrl+V 由 RDP 转发给远程，剪贴板需
    经重定向异步同步，注入前应等待更久，否则远程可能粘到旧内容。
    """
    if not hwnd:
        return False
    pid = _pid_of(hwnd)
    if pid and _proc_name(pid) == "mstsc.exe":
        return True
    if _class_name(hwnd) in _RDP_WINDOW_CLASSES:
        return True
    root = _user32.GetAncestor(hwnd, 2)   # GA_ROOT：RDP 画面嵌套在 mstsc 主窗口下
    return bool(root) and _class_name(root) in _RDP_WINDOW_CLASSES


def _is_valid_target(hwnd):
    """可作为注入目标的窗口：非空、非自身进程、非桌面、非任务栏、非系统工具。"""
    return (bool(hwnd) and not _is_own(hwnd)
            and not _is_desktop(hwnd) and not _is_taskbar(hwnd)
            and not _is_tool_window(hwnd))


def _desc(hwnd):
    """诊断：窗口标题/类名/PID。"""
    if not hwnd:
        return "None"
    title = ctypes.create_unicode_buffer(128)
    cls = ctypes.create_unicode_buffer(128)
    _user32.GetWindowTextW(hwnd, title, 128)
    _user32.GetClassNameW(hwnd, cls, 128)
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return (f"hwnd=0x{int(hwnd):x} pid={pid.value} "
            f"title={title.value!r} class={cls.value!r}")


def capture_focus():
    """听写开始时调用：记录当前前台窗口 = 文字要注入的目标窗口。

    规则：
      - 前台是**有效目标**（外部程序、非桌面、非任务栏、非系统工具）→ 记为 _target；
      - 前台是**本程序 / 桌面 / 任务栏 / 系统工具(MouseWithoutBorders 等)** →
        用**鼠标指向的窗口**作目标（用户听写时鼠标通常停在目标输入框上）；
      - 鼠标下也无效 → 保留上一次的 _target（避免伪前台把 _target 洗掉）。
    """
    global _target
    hwnd = _user32.GetForegroundWindow()
    if _is_valid_target(hwnd):
        _target = hwnd
    else:
        under = _window_under_mouse()
        if _is_valid_target(under):
            _target = under


def _force_foreground(hwnd):
    """把 hwnd 提到前台（跨线程用 AttachThreadInput 突破前台锁定）。"""
    if _user32.GetForegroundWindow() == hwnd:
        return
    cur_tid = _k32.GetCurrentThreadId()
    tgt_tid = _user32.GetWindowThreadProcessId(hwnd, None)
    attached = bool(tgt_tid) and tgt_tid != cur_tid
    try:
        if attached:
            _user32.AttachThreadInput(cur_tid, tgt_tid, True)
        _user32.SetForegroundWindow(hwnd)
        _user32.BringWindowToTop(hwnd)
    finally:
        if attached:
            _user32.AttachThreadInput(cur_tid, tgt_tid, False)
    time.sleep(0.01)   # 等焦点切换生效（2026-11-21 0.03→0.01，缩短 over→出字）


def restore_focus():
    """每次注入前调用：确保注入目标窗口在前台，文字落到其光标处。

    - 前台是**有效目标**（真实应用窗口）→ 以它为新目标（用户可能切换过窗口）；
    - 前台是**任务栏/桌面/本程序**（伪前台，无真实光标）→ 不覆盖目标，
      把听写开始时记录的真实目标窗口提到前台（修复"注入进任务栏"问题）。
    """
    global _target
    fg = _user32.GetForegroundWindow()
    if _is_valid_target(fg):
        _target = fg
        return
    if _target and _user32.IsWindow(_target) and _is_valid_target(_target):
        _force_foreground(_target)


def _window_under_mouse():
    """鼠标指向的窗口（跳过自身/桌面/任务栏）。"""
    pt = wintypes.POINT()
    _user32.GetCursorPos(ctypes.byref(pt))
    hwnd = _user32.WindowFromPoint(pt)
    if _is_valid_target(hwnd):
        return hwnd
    return 0


def _send_ctrl_v() -> bool:
    """模拟 Ctrl+V。SendInput 一次性原子发送 Ctrl 按下→V→Ctrl 释放。

    2026-11-21：改为 SendInput（_send_vk，虚拟键码方式）替代 keyboard.press/release。
    keyboard 库用 keybd_event 发物理按键且不带 LLKHF_INJECTED，会污染
    WH_KEYBOARD_LL 钩子（F3 失效 + 叮咚）。SendInput + LLKHF_INJECTED 不再干扰。

    不再用 GetAsyncKeyState 确认 Ctrl 生效：SendInput 是同步可靠注入，Ctrl+V
    由 SendInput 一次调用原子发送（Ctrl down → V down → V up → Ctrl up），
    不存在「Ctrl 未生效就发 v」的裸 v 窗口。实测在部分会话里 GetAsyncKeyState
    无法反映 SendInput 状态（确认永远失败 → 每次都回退 type → Unicode 在
    Terminal 等窗口失效 →「按 F3 完全无法输入」），故移除轮询，改为固定
    微延时保障事件串到达目标窗口。
    """
    VK_CONTROL = 0x11
    VK_V = 0x56
    # Ctrl down → 微小间隔（确认 Ctrl 到达）→ V down/up → Ctrl up
    _send_vk(VK_CONTROL)
    time.sleep(0.01)
    _send_vk(VK_V)
    _send_vk(VK_V, True)
    _send_vk(VK_CONTROL, True)
    return True


def _timed(fn, timeout=0.5, default=None):
    """在独立线程执行 fn，超时返回 (False, default)。

    剪贴板所有者窗口卡死时，GetClipboardData/SetClipboardData 会**永久阻塞**
    （内核要等所有者处理 WM_RENDERALLFORMATS）。不加时限会把调用线程拖死——
    实测曾因此卡死 WS event loop，导致所有连接握手超时。
    """
    box = {"v": default, "ok": False}

    def run():
        try:
            box["v"] = fn()
            box["ok"] = True
        except Exception:
            box["ok"] = False

    t = threading.Thread(target=run, daemon=True, name="vt-clip")
    t.start()
    t.join(timeout)
    return box["ok"], box["v"]


def _is_tsf_only(hwnd) -> bool:
    """是否 Windows Terminal 等 TSF-only 窗口（SendInput Unicode 不上屏）。

    2026-12-03 实测：type 方式（KEYEVENTF_UNICODE）在 Windows Terminal
    完全不显示（0 字上屏），而 Ctrl+V 粘贴正常——WT 用 TSF 处理文本输入，
    忽略 VK_PACKET/Unicode 注入。目标为 CASCADIA 窗口时 type 必须升级 paste。
    """
    if not hwnd:
        return False
    cls = ctypes.create_unicode_buffer(64)
    _user32.GetClassNameW(hwnd, cls, 64)
    return cls.value == "CASCADIA_HOSTING_WINDOW_CLASS"


def inject_text(text: str, method: str = "paste"):
    """把 text 注入目标窗口的**光标处**。"""
    if not text:
        return
    print(f"[inject] 准备注入 {text!r}，方法={method}")
    restore_focus()
    # 目标优先级：记录目标 -> 鼠标指向窗口 -> 前台窗口
    hwnd = _target if _is_valid_target(_target) else 0
    if not hwnd:
        hwnd = _window_under_mouse()
        if hwnd:
            _force_foreground(hwnd)
    if not hwnd:
        hwnd = _user32.GetForegroundWindow()
    print(f"[inject] 目标窗口={_desc(hwnd)}")
    fg_after = _user32.GetForegroundWindow()
    print(f"[inject] 注入前前台={_desc(fg_after)}")
    # ★ 2026-12-11 修复（淘宝页「转录文字进小窗口/消失」）：
    #   MouseWithoutBordersHelper 等跨机鼠标共享的置顶 Helper 窗口会在
    #   restore_focus 之后、Ctrl+V 发出之前抢走前台，使 Ctrl+V 落到错误
    #   窗口（文字出现在 Helper 的小窗里，或直接消失）。发送前强制恢复
    #   前台到目标窗口，再发 Ctrl+V，杜绝竞态。
    if hwnd and fg_after != hwnd:
        print(f"[inject] 前台被后台置顶窗口抢走({_desc(fg_after)})，"
              f"强制恢复到目标 {_desc(hwnd)}")
        _force_foreground(hwnd)
        fg_after = _user32.GetForegroundWindow()
        print(f"[inject] 恢复后前台={_desc(fg_after)}")
    if method == "type" and _is_tsf_only(hwnd):
        # Windows Terminal 不收 Unicode 注入（实测 0 字上屏），改用粘贴
        print("[inject] 目标为 Windows Terminal，type 不上屏，改用 paste")
        method = "paste"
    if method == "type":
        _type_text(text)
        return
    # 默认 paste：剪贴板 + Ctrl+V。剪贴板两步都必须限时，
    # 否则所有者窗口一卡，本函数永不返回。
    _timed(lambda: pyperclip.paste(), 0.4)          # 读旧内容（仅用于容错，忽略结果）
    ok, _ = _timed(lambda: pyperclip.copy(text), 0.8)
    if not ok:
        # 剪贴板卡死 → 回退逐字输入，保证本函数一定返回
        print("[inject] 剪贴板写入超时，回退 type 方式")
        try:
            _type_text(text)
        except Exception as e:
            print(f"[inject] 回退失败: {e}")
        return
    # 等待剪贴板同步：本机 5ms 够；跨 RDP 时剪贴板经重定向异步同步，需更久，
    # 否则远程会话可能粘到旧内容（2026-11-21 本机 0.02→0.005；2026-12-19 加 RDP 检测）。
    delay_ms = 300 if _is_rdp_window(hwnd) else 5
    time.sleep(delay_ms / 1000.0)
    ok, sent = _timed(_send_ctrl_v, 0.5, default=False)
    if not (ok and sent):
        # Ctrl 未生效 / 超时 → 回退逐字输入，保证文字上屏且绝不漏裸 'v'
        print("[inject] Ctrl+V 未确认生效，回退 type 方式")
        try:
            _type_text(text)
        except Exception as e:
            print(f"[inject] 回退失败: {e}")


def _ensure_target_foreground():
    """发送前强制目标窗口在前台（防 MWB 等置顶 Helper 抢前台吞掉按键）。

    2026-12-12 实测：MouseWithoutBorders 的置顶 Helper 窗口会在 restore_focus 之后、
    真正发键之前抢走前台，导致退格（inject_backspace）落到 Helper/丢失——听写结束时
    _inject 按 _live_injected 回退的多余退格没删掉屏幕上已实时注入的字，随后又贴上
    修正后的文本 → 整句重复（用户实测「要修改要修改…」，仅本机 MWB 运行时出现）。
    inject_text 已有同类守卫（2026-12-11），这里统一抽出，给退格/回车/空格也加上。
    """
    hwnd = _target if _is_valid_target(_target) else 0
    if not hwnd:
        hwnd = _window_under_mouse()
        if hwnd:
            _force_foreground(hwnd)
    if not hwnd:
        hwnd = _user32.GetForegroundWindow()
    if hwnd and _user32.GetForegroundWindow() != hwnd:
        _force_foreground(hwnd)
    return hwnd


def inject_enter():
    """发送回车（用于听写结束自动发送）。"""
    restore_focus()
    _ensure_target_foreground()
    _send_key(_SC_ENTER)
    _send_key(_SC_ENTER, True)


def inject_backspace():
    """发送退格（删除一个字/字符）。"""
    restore_focus()
    _ensure_target_foreground()
    _send_key(_SC_BACKSPACE)
    _send_key(_SC_BACKSPACE, True)


def inject_space():
    """发送空格。"""
    restore_focus()
    _ensure_target_foreground()
    _send_key(_SC_SPACE)
    _send_key(_SC_SPACE, True)

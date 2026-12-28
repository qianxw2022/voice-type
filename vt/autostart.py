# -*- coding: utf-8 -*-
"""开机启动（HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run）管理。

2026-12-21 新增设置项「开机启动」：勾选后把本程序写入当前用户启动项，
登录 Windows 后自动启动（电脑开机 → 登录 → vt 自己起来，浮窗话筒就位）。

设计要点（踩坑记录，别改回去）：
- **只写 HKCU**：安装包 PrivilegesRequired=lowest（免管理员），用户级启动项
  不需要提权；换用户/注销互不影响。
- **命令必须是真实 exe 的完整路径并带引号**（安装目录可能含空格）。PyInstaller
  onedir 下 sys.frozen=True、sys.executable=voice_type.exe，直接用；开发态
  （python main.py）退化为 pythonw.exe + main.py，方便本机调试。
  历史坑：另一项目 Nuitka 把 sys.executable 指向安装目录下不存在的 python.exe，
  写进启动项后开机被 Windows 静默跳过 —— 这里加 exists() 校验 + 目录扫描兜底。
- **写入后回读校验**，失败把错误文本返回给 UI 弹窗，不静默失败。
- 启动时 repair() 自愈：配置勾选但注册表缺失/指向旧路径 → 重写；配置未勾选
  但注册表有残留（旧安装/手工添加）→ 删除，保证「勾选框 = 实际行为」。
"""
import sys
from pathlib import Path

RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# 注册表值名（ASCII，避免编码问题；卸载器 installer/setup.iss 里同步删这个值）
VALUE_NAME = "VTVoiceType"


def _winreg():
    import winreg
    return winreg


def _program_exe() -> Path:
    """返回真实可执行文件路径：打包态=voice_type.exe；开发态=pythonw.exe。"""
    exe = Path(sys.executable).resolve()
    if getattr(sys, "frozen", False):
        if exe.exists():
            return exe
        # 兜底：sys.executable 不可信时，在它旁边找真实程序 exe（排除 python*/unins*）
        try:
            for cand in sorted(exe.parent.glob("*.exe")):
                name = cand.name.lower()
                if name.startswith("python") or name.startswith("unins"):
                    continue
                return cand
        except Exception:
            pass
        return exe
    # 开发态：优先 pythonw.exe（无控制台窗口）
    pyw = exe.with_name("pythonw.exe")
    return pyw if pyw.exists() else exe


def command() -> str:
    """启动命令：打包态 = "D:\\VoiceType\\voice_type.exe"；开发态 = "pythonw" "main.py"。"""
    exe = _program_exe()
    if getattr(sys, "frozen", False):
        return f'"{exe}"'
    main_py = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{exe}" "{main_py}"'


def current_value() -> str:
    """读取当前用户启动项的值；不存在（或读不到）返回空字符串。"""
    try:
        winreg = _winreg()
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_READ) as k:
            try:
                val, _typ = winreg.QueryValueEx(k, VALUE_NAME)
                return str(val)
            except FileNotFoundError:
                return ""
    except OSError:
        return ""


def is_enabled() -> bool:
    """启动项是否存在。"""
    return bool(current_value())


def set_enabled(enabled: bool) -> tuple:
    """写入 / 删除开机启动项。返回 (ok, 说明)；失败时说明给 UI 弹窗用。"""
    winreg = _winreg()
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            if enabled:
                target = _program_exe()
                # 目标必须真实存在，否则开机时被 Windows 静默跳过（历史坑）
                if not target.exists():
                    return False, f"程序文件不存在：{target}"
                winreg.SetValueEx(k, VALUE_NAME, 0, winreg.REG_SZ, command())
            else:
                try:
                    winreg.DeleteValue(k, VALUE_NAME)
                except FileNotFoundError:
                    pass
    except OSError as e:
        return False, f"写注册表失败：{e}"
    # 回读校验：确保真的写进去了 / 真的删掉了
    cur = current_value()
    if enabled:
        if cur != command():
            return False, f"写入后回读不一致（当前值：{cur or '空'}）"
        return True, cur
    if cur:
        return False, f"删除后仍有残留：{cur}"
    return True, ""


def repair(cfg) -> None:
    """启动自愈：让注册表启动项与配置项 autostart 保持一致（在 GUI 之前调用）。"""
    try:
        want = bool(getattr(cfg, "autostart", False))
        cur = current_value()
        if want:
            cmd = command()
            if cur != cmd:
                ok, msg = set_enabled(True)
                print(f"[autostart] 自愈：写入启动项 -> {'OK' if ok else 'FAIL ' + msg}")
            else:
                print(f"[autostart] 启动项已就绪：{cur}")
        elif cur:
            ok, msg = set_enabled(False)
            print(f"[autostart] 配置未勾选，清除残留启动项 -> {'OK' if ok else 'FAIL ' + msg}")
        else:
            print("[autostart] 未启用开机启动")
    except Exception as e:
        print(f"[autostart] 自愈失败: {e}")

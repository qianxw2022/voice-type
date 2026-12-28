# -*- coding: utf-8 -*-
"""全局快捷键：按住说话（按下开始听写，松开停止）。

用 keyboard 的 on_press_key / on_release_key 实现「按住说话」模式：
  - 按下热键 → on_press()（engine.request_listen(True) → 开始听写）
  - 松开热键 → on_release()（engine.request_listen(False) → 停止听写并注入）

注意：keyboard 的 on_press_key 在**按住期间会因系统键盘自动重复多次触发**，
故 _fire_press 做去抖（忽略 300ms 内重复 press），避免刷屏/误重启。
回调在 keyboard 的钩子线程，必须轻量；业务侧用 Qt signal 转到主线程
（engine.request_listen 内部 emit _listen_req，主线程执行，见 engine.py）。
备用键（hotkey_alt）仍为切换式触发（on_alt）。

2026-12-28：支持**多个快捷键**（hotkey_toggles 列表，如 F2/F3/F4 同时注册）。
用户在某软件（如 OpenCode）里 F2 冲突时，可立即改用 F3/F4，不必重进设置重设。
"""
import time

import keyboard

from .config import Config


class HotkeyManager:
    # 去抖窗口：忽略 300ms 内的重复 press（键盘自动重复间隔通常 250~500ms）
    PRESS_DEBOUNCE_S = 0.3

    def __init__(self, cfg: Config, on_press=None, on_release=None, on_alt=None):
        self.cfg = cfg
        self.on_press = on_press        # 按下热键（开始听写）
        self.on_release = on_release    # 松开热键（停止听写）
        self.on_alt = on_alt
        self._press_handles = []
        self._release_handles = []
        self._alt_handles = []
        self._last_press_ts = 0.0

    def _keys(self):
        """当前要注册的快捷键列表（hotkey_toggles；兼容旧单键 hotkey_toggle）。

        去空/去重（保序）；空结果回退 F3，保证至少有一个可用键。
        """
        keys = getattr(self.cfg, "hotkey_toggles", None)
        if not keys:
            keys = [self.cfg.hotkey_toggle]
        out, seen = [], set()
        for k in keys:
            s = str(k).strip()
            if s and s.lower() not in seen:
                seen.add(s.lower())
                out.append(s)
        return out or ["F3"]

    def start(self):
        if not self.cfg.enable_hotkey:
            return
        try:
            for key in self._keys():
                self._press_handles.append(keyboard.on_press_key(key, self._fire_press))
                self._release_handles.append(keyboard.on_release_key(key, self._fire_release))
            if self.on_alt:
                self._alt_handles.append(
                    keyboard.add_hotkey(self.cfg.hotkey_alt, self._fire_alt)
                )
        except Exception as e:
            print(f"[hotkey] 注册热键失败: {e}")
        print(f"[hotkey] 已注册热键: {', '.join(self._keys())}"
              f"（按住说话：按下开始、松开结束）")

    def reregister(self):
        """按当前配置重新注册热键（先卸载旧钩子，再按新键重挂）。

        2026-11-28：设置里改「激活快捷键」只写配置、从不重挂钩子，导致
        旧键钩子在但不匹配（_match 拿新值比较）、新键没钩 → 新旧键同时失效。
        2026-12-28：多键场景同样适用（改键列表后重挂）。
        """
        self.stop()
        self.start()

    def _match(self, e):
        """是否当前热键之一（e.name 小写，与配置键不区分大小写比较）。"""
        try:
            return str(e.name).lower() in {k.lower() for k in self._keys()}
        except Exception:
            return False

    def _fire_press(self, e):
        if not self._match(e):
            return
        # 去抖：按住期间系统键盘自动重复会多次触发 on_press，忽略 300ms 内重复
        now = time.time()
        if now - self._last_press_ts < self.PRESS_DEBOUNCE_S:
            return
        self._last_press_ts = now
        print(f"[hotkey] 按下 {e.name} → 开始听写")
        if self.on_press:
            try:
                self.on_press()
            except Exception as ex:
                print(f"[hotkey] press error: {ex}")

    def _fire_release(self, e):
        if not self._match(e):
            return
        print(f"[hotkey] 松开 {e.name} → 停止听写")
        if self.on_release:
            try:
                self.on_release()
            except Exception as ex:
                print(f"[hotkey] release error: {ex}")

    def _fire_alt(self):
        if self.on_alt:
            try:
                self.on_alt()
            except Exception as e:
                print(f"[hotkey] alt error: {e}")

    def stop(self):
        for h in self._press_handles + self._release_handles:
            if h:
                try:
                    keyboard.unhook(h)
                except Exception:
                    pass
        for h in self._alt_handles:
            try:
                keyboard.remove_hotkey(h)
            except Exception:
                pass
        self._press_handles = []
        self._release_handles = []
        self._alt_handles = []

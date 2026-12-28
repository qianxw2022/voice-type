# -*- coding: utf-8 -*-
"""语音播报：识别结果朗读（Windows SAPI，零依赖）。

用 Windows 自带 System.Speech（PowerShell 调用），支持中文语音包。
后台线程朗读，不阻塞主线程 / 注入流程。失败静默，不影响主流程。
"""
import os
import subprocess
import threading


def speak(text: str):
    """后台朗读 text（Windows SAPI）。文本通过环境变量传递，避免引号转义问题。"""
    if not text or not text.strip():
        return

    def _run():
        try:
            env = dict(os.environ)
            env["VT_TEXT"] = text
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Add-Type -AssemblyName System.Speech; "
                 "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak($env:VT_TEXT)"],
                env=env, capture_output=True, timeout=30,
                # 2026-12-02: 窗口化 PyInstaller 程序子进程默认会弹控制台黑窗，
                # 松开 F3 播报时 PowerShell 黑窗一闪而过；补 CREATE_NO_WINDOW。
                creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()

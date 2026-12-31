# -*- coding: utf-8 -*-
"""轻量中英双语：tr() 按 Windows 显示语言返回中/英文案。

国际版（2026-12-28）：系统为英文时界面自动英文；系统为中文时界面中文（默认）。
海外用户（英文系统）自动英文，中文用户不受影响；无需设置项。
后续如需强制语言，可 set_language("zh"/"en")。
"""
import ctypes

_lang = None  # None=跟随系统；"zh"/"en"=强制


def _sys_is_english():
    """Windows 主显示语言是否为英文（主语言 ID == LANG_ENGLISH(0x09)）。"""
    try:
        langid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return (langid & 0x3FF) == 0x09
    except Exception:
        return False


def set_language(lang):
    global _lang
    _lang = lang


def language():
    if _lang:
        return _lang
    return "en" if _sys_is_english() else "zh"


# 中文 -> 英文（未命中则原样返回；仅覆盖用户可见文案，注释/日志不动）
EN = {
    # ---- 模型显示名（paths.ASR_MODELS / model_manager.REGISTRY title）----
    "中文 · 快速版（14M，2023）": "Chinese · Fast (14M, 2023)",
    "中文 · 准确版（2025）": "Chinese · Accurate (2025)",
    "中英双语 · 高识别率（2026 流式）": "Chinese-English · Bilingual (2026)",
    "English · Streaming (2023)": "English · Streaming (2023)",
    "语音识别 · 中文快速版（14M）": "Speech · Chinese Fast (14M)",
    "语音识别 · 中文准确版（2025）": "Speech · Chinese Accurate (2025)",
    "语音识别 · 中英双语（2026 流式）": "Speech · Chinese-English (2026 streaming)",
    "语音识别 · 英文流式（2023）": "Speech · English Streaming (2023)",

    # ---- 启动提示（双击快捷方式后立即显示，消除模型加载无反馈疑虑）----
    "vt输入法启动中...": "VoiceType starting...",

    # ---- 设置页：音源/开关 ----
    "语音播报": "Voice feedback",
    "本机mic": "PC mic",
    "手机": "Phone",
    "网络": "Network",
    "ESP32麦": "ESP32 mic",
    "声纹识别": "Voiceprint",
    "字幕": "Subtitles",
    "中英混合": "Chinese+English",

    # ---- 设置页：模型 ----
    "模型": "Model",
    "语音识别模型：": "Speech model:",
    "精度：": "Precision:",

    # ---- 模型下载/管理（文件菜单 → 模型管理窗口）----
    "模型管理": "Model Management",
    "模型下载": "Model Download",
    "全选未安装": "Select all missing",
    "全不选": "Select none",
    "下载所选": "Download selected",
    "保存位置": "Save location",
    "✓ 已安装": "✓ Installed",
    "（未下载）": "(not downloaded)",
    "下载完成": "Download complete",
    "下载未完成": "Download incomplete",
    "下载失败": "Download failed",
    "未知错误": "Unknown error",
    "未配置模型服务器地址，无法下载。": "No model server address configured.",
    "没有选中需要下载的模型。": "No models selected to download.",
    "所选模型已下载完成。": "Selected models downloaded.",
    "正在连接模型服务器…": "Connecting to model server…",
    "勾选要下载的模型（未安装的默认勾选），点「下载所选」。已安装的不可勾选。":
        "Check models to download (missing checked by default). Installed are disabled.",
    "下载后可随时在设置里切换使用（如中英双语 2026、14M 快速版、英文、声纹）。":
        "Downloaded models can be switched in settings (e.g. bilingual 2026, 14M fast, English, voiceprint).",
    "⚠ 未配置模型服务器地址（models_base_url / models_url.txt / VT_MODELS_URL）。":
        "⚠ No model server address configured (models_base_url / models_url.txt / VT_MODELS_URL).",
    "快速（int8）": "Fast (int8)",
    "准确（fp32）": "Accurate (fp32)",
    "语义指令（发送/删除/换行/回车/空格/取消）": "Semantic commands (send/delete/newline/enter/space/cancel)",
    "自动标点（自动添加逗号/句号/空格）": "Auto punctuation (commas/periods/spaces)",

    # ---- 设置页：白名单 ----
    "同音字白名单": "Homophone whitelist",
    "同音字纠错（识别出同音字时优先用白名单里的写法）": "Homophone correction (prefer whitelist spelling)",
    "声调一致（只有声调也相同才替换，更保守）": "Same tone only (more conservative)",
    "管理白名单…": "Manage whitelist…",

    # ---- 设置页：快捷键与唤醒 ----
    "快捷键与唤醒": "Hotkeys & wake word",
    "激活快捷键（可多个）：": "Activation hotkeys (multiple):",
    "唤醒词：": "Wake word:",
    "启用语音唤醒": "Enable voice wake",
    "语音结束后延时：": "Tail silence (s):",
    "如 F2,F3,F4（多个用逗号或空格分隔）": "e.g. F2,F3,F4 (comma/space separated)",
    "任选一个或自己输入一个唤醒词": "Pick one or type your own wake word",

    # ---- 设置页：其他 ----
    "其他设置": "Other",
    "听写结束自动回车": "Press Enter after dictation",
    "流式输出": "Live output",
    "开机启动": "Start with Windows",
    " 秒": " s",
    "已注册声纹": "Voiceprint registered",
    "未注册声纹（请到 文件→声纹注册）": "Voiceprint not registered (File → Voiceprint register)",

    # ---- 主窗口：标题/菜单/按钮 ----
    "VT·语音输入法": "VT·Voice Input",
    "文件": "File",
    "帮助": "Help",
    "退出": "Exit",
    "隐藏界面": "Hide window",
    "手机端安装": "Phone install",
    "手机扫码安装": "Install via QR code",
    "手机连接": "Phone connect",
    "手机扫码配对": "Pair via QR code",
    "ESP32连接设置": "ESP32 settings",
    "声纹注册": "Voiceprint register",
    "字幕设置": "Subtitle settings",
    "同音字白名单": "Homophone whitelist",
    "开机检查新版本": "Check for updates on start",
    "强制更新": "Force update",
    "使用手册": "User manual",
    "关于": "About",
    "复制下载地址": "Copy download link",
    "关闭": "Close",
    "二维码": "QR code",
    "二维码失败": "QR failed",

    # ---- 首次使用下载模型弹窗 ----
    "首次使用 · 下载语音模型": "First run · Download speech model",
    "<b>首次使用需要下载语音模型</b>": "<b>First run: download speech model</b>",
    "复制地址": "Copy address",
    "跳过（降级运行）": "Skip (degraded)",
    "开始下载": "Start download",
    "取消下载": "Cancel download",
    "正在连接模型服务器…": "Connecting to model server…",
    "正在取消…": "Cancelling…",
    "下载未完成": "Download incomplete",
}


def tr(text):
    """按当前语言返回文案；英文系统用英文，否则中文。"""
    if language() == "en":
        return EN.get(text, text)
    return text

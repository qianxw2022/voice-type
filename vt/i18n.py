# -*- coding: utf-8 -*-
"""轻量中英双语：tr() 按当前界面语言返回中/英文案。

语言来源（优先级）：
  1. 用户设置：设置页「其他设置 → 英文界面」复选框 → 写入 vt_config.json 的 ui_lang
     （"en"=English， "zh"=中文）；启动时 main.py 调 apply_config(cfg) 生效。
  2. 未设置（""=跟随系统）：Windows 主显示语言为英文 → 英文，否则中文。

切换语言后：主界面立即重建刷新（MainWindow._on_language_changed），新开窗口即用新语言；
浮窗右键菜单在下次打开时取新文案。tr2(zh, en) 用于双语标签（如「其他设置（Other Settings）」
「英文界面（English UI）」），让英文用户在满屏中文时也能找到语言切换入口。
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
    """lang: None=跟随系统；"zh"/"en"=强制。"""
    global _lang
    _lang = lang or None


def apply_config(cfg):
    """按配置 ui_lang 设置界面语言（main.py 启动时、设置页切换时调用）。"""
    v = str(getattr(cfg, "ui_lang", "") or "").strip().lower()
    set_language(v if v in ("zh", "en") else None)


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
    "语音识别 · 中文快速版（14M）": "Speech · Chinese Fast (14M)",
    "语音识别 · 中文准确版（2025）": "Speech · Chinese Accurate (2025)",
    "唤醒词 · 中英（3M）": "Wake word · zh+en (3M)",
    "标点恢复 · 中英": "Punctuation · zh+en",
    "语义指令 · bge-small-zh": "Semantic commands · bge-small-zh",
    "声纹识别 · ERes2Net 中文": "Voiceprint · ERes2Net zh",
    "中英混合识别": "Chinese+English (bilingual)",
    "纯中文识别": "Chinese only",
    "纯中文识别（体积小）": "Chinese only (compact)",
    "纯英文识别（国际版）": "English only (international)",
    "语音唤醒": "Voice wake",
    "自动补逗号句号": "Auto commas/periods",
    "语音指令识别": "Voice command classification",
    "说话人验证": "Speaker verification",

    # ---- 启动提示 ----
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
    "<b>模型下载 / 管理</b>": "<b>Model download / manage</b>",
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
    "模型原始下载地址：可选中复制，也可复制到浏览器手动下载":
        "Original model URL: select to copy, or paste in a browser to download manually",
    "安装包只包含程序，大模型需要单独下载。<br>"
    "本次将下载以下 %d 个模型（约 <b>%d MB</b>），保存到程序目录的 <code>models/</code> 下，<br>"
    "下载完成后启动不再需要联网。<br>"
    "每个模型下方给出了<b>原始下载地址</b>，也可复制后用浏览器手动下载。":
        "The installer contains only the program; large models are downloaded separately.<br>"
        "About to download %d model(s) (approx. <b>%d MB</b>) into <code>models/</code> of the program folder.<br>"
        "After downloading, startup no longer needs network access.<br>"
        "Each model shows its <b>original download URL</b>; you can also copy it and download with a browser.",
    "安装包只包含程序，大模型需要单独下载。<br>"
    "请勾选要现在下载的模型（语音识别模型为必需），取消勾选的模型之后可在"
    "「文件 → 模型下载」中再下；<br>"
    "全部 %d 个模型约 <b>%d MB</b>，保存到程序目录的 <code>models/</code> 下，<br>"
    "下载完成后启动不再需要联网。<br>"
    "每个模型下方给出了<b>原始下载地址</b>，也可复制后用浏览器手动下载。":
        "The installer contains only the program; large models are downloaded separately.<br>"
        "Tick the models to download now (the speech-recognition model is required); unticked ones can be "
        "downloaded later from File → Model Download.<br>"
        "All %d model(s) total approx. <b>%d MB</b>, saved to <code>models/</code> of the program folder.<br>"
        "After downloading, startup no longer needs network access.<br>"
        "Each model shows its <b>original download URL</b>; you can also copy it and download with a browser.",
    "（必需）": " (required)",
    "下载语音模型": "Download speech models",
    "请至少勾选一个模型": "Please tick at least one model",
    "缺少模型": "Models missing",
    "未配置模型下载地址（models_url.txt / models_base_url）。":
        "No model download URL configured (models_url.txt / models_base_url).",
    "下载模型": "Download models",
    "以下已启用的功能需要下载模型：\n%s\n\n约 %d MB，是否现在从模型服务器下载？":
        "The following enabled features need models downloaded:\n%s\n\nApprox. %d MB. Download from the model server now?",
    "已暂不下载；相关功能需在「文件 → 模型下载」中下载模型后生效。":
        "Skipped for now; the related features take effect after downloading models from File → Model Download.",
    "    约 %d MB": "    ~%d MB",
    "    （%s）": "    (%s)",
    "保存位置：%s": "Save location: %s",
    "⚠ 磁盘剩余空间可能不足：需要约 %d MB，剩余 %d MB。\n保存位置：%s":
        "⚠ Disk space may be insufficient: need about %d MB, free %d MB.\nSave location: %s",
    "缺少语音模型": "Speech models missing",
    "当前配置需要的语音模型不存在，且未配置模型下载地址。\n\n"
    "请把模型手动放到：\n%s\n\n"
    "或配置模型服务器地址后重新启动（任选其一）：\n"
    "  1. vt_config.json 里填 models_base_url\n"
    "  2. 在程序目录新建 models_url.txt，内容为服务器地址\n"
    "  3. 设置环境变量 VT_MODELS_URL":
        "The speech models required by the current configuration are missing and no model server URL is configured.\n\n"
        "Please place the models manually into:\n%s\n\n"
        "Or configure a model server URL and restart (any one):\n"
        "  1. set models_base_url in vt_config.json\n"
        "  2. create models_url.txt next to the program containing the server URL\n"
        "  3. set the environment variable VT_MODELS_URL",
    "模型仍不完整": "Models still incomplete",
    "语音识别模型仍然缺失，程序无法启动：\n":
        "Speech recognition model is still missing; the program cannot start:\n",
    "已取消下载": "Download cancelled",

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
    "英文界面": "English interface",
    "勾选=英文界面，取消=中文界面（切换后重启程序生效）":
        "Checked = English UI, unchecked = Chinese UI (restart the program to apply)",
    "勾选=英文界面，取消=中文界面（切换后界面立即刷新）":
        "Checked = English UI, unchecked = Chinese UI (the interface refreshes immediately)",
    "界面语言": "Interface language",
    "界面语言已切换，重启程序后生效。": "Interface language changed. Restart the program to apply.",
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
    "开机检查新版本": "Check for updates on start",
    "强制更新": "Force update",
    "使用手册": "User manual",
    "关于": "About",
    "复制下载地址": "Copy download link",
    "关闭": "Close",
    "取消": "Cancel",
    "二维码": "QR code",
    "二维码失败": "QR failed",
    "硬件检测": "Hardware check",
    "检查更新中…": "Checking for updates…",
    "下载中…%d%%": "Downloading…%d%%",
    "正在重装…": "Reinstalling…",
    "正在重装 v%s…": "Reinstalling v%s…",
    "强制更新失败": "Force update failed",
    "未能获取版本信息，未执行重装。请检查网络后重试。":
        "Could not fetch version info; reinstall not performed. Check your network and retry.",
    "关于 VT·语音输入法": "About VT·Voice Input",
    "VT·语音输入法（Voice Type）\n\n"
    "手机/本机麦克风 → 语音识别 → 自动注入文字\n"
    "模型：语音识别 大/小（可选）+ 语义指令 + 标点恢复\n"
    "浮窗为主入口：双击话筒打开本窗口":
        "VT·Voice Input (Voice Type)\n\n"
        "Phone / PC microphone → speech recognition → auto typing\n"
        "Models: ASR large/small (optional) + semantic commands + punctuation\n"
        "The floating mic is the main entry: double-click it to open this window",
    "扫码即可下载安装": "Scan to download and install",
    "您已注册过声纹。\n是否重新注册并覆盖旧的声纹？":
        "A voiceprint is already registered.\nRegister again and overwrite the old one?",
    "打开失败：%s": "Failed to open: %s",

    # ---- 设置页提示（tooltip）----
    "手机当麦克风：手机连上后说话，文字注入本机输入框。\n勾选后输入音源从手机来（与「网络」同为一路音源，二者勾其一）。":
        "Phone as microphone: speak after the phone connects, text is typed on this PC.\n"
        "Checked = audio comes from the phone (same source as Network; check one of them).",
    "网络：接收网络音频流（WebSocket 端口 8090）注入文字，本机不采集麦克风。\n"
    "适合远程/异地语音输入：别的电脑（或手机）把音频经 WS 推过来，本机识别后注入当前输入框。\n"
    "新机器只需装好 vt 并勾选此项即可当接收端。":
        "Network: receive network audio (WebSocket port 8090) and type text; the local mic is not used.\n"
        "Great for remote input: another PC (or phone) pushes audio over WS; this PC recognizes and types it.\n"
        "A new machine only needs vt installed with this option checked to act as the receiver.",
    "打开白名单管理窗口：加入 / 删除 / 批量导入 / 导出。\n"
    "例：加入「重新」后，说出来的「冲薪 / 中芯」都会变成「重新」。\n"
    "词表存在用户数据目录，可随时增删，也支持直接用记事本编辑。":
        "Open the whitelist manager: add / delete / batch import / export.\n"
        "Example: after adding a word, homophone misrecognitions are replaced with it.\n"
        "The word list lives in the user data folder and can be edited with Notepad.",
    "可同时注册多个快捷键（逗号或空格分隔），如 F2,F3,F4。\n"
    "某软件里 F2 冲突时，可立即改用 F3/F4，不必重进设置重设。\n"
    "每个键都是「按住说话」：按下开始听写、松开停止并注入。":
        "Multiple hotkeys can be registered (comma/space separated), e.g. F2,F3,F4.\n"
        "If F2 conflicts with an app, switch to F3/F4 instantly without reopening settings.\n"
        "Each key is push-to-talk: press to start dictation, release to stop and type.",
    "任选一个或自己输入一个唤醒词（空格分隔，可多个）。\n"
    "任意中文词都可以（ASR 唤醒识别，拼音容错）；默认「我说」。\n"
    "设置后即生效，说该词即可唤醒听写。":
        "Pick one or type your own wake word (space separated, multiple allowed).\n"
        "Any Chinese word works (ASR wake matching with pinyin tolerance); default: 我说.\n"
        "Takes effect immediately; say the word to start dictation.",
    "语音结束后的补静音秒数（决定末尾字是否完整识别）。\n"
    "实测低于 2.5 秒会丢尾字，故下限 2.0；默认 3.0 最稳。\n"
    "2.5~3.0 稳妥且较快；再大只更慢不会更准。":
        "Seconds of trailing silence after speech (decides whether the last character is recognized).\n"
        "Below 2.5 s the last character can be lost, so the minimum is 2.0; default 3.0 is safest.\n"
        "2.5~3.0 is reliable and faster; larger only slows down.",
    "勾选后边说边把文字实时注入目标应用；不勾选则听写结束后一次性注入":
        "Checked = type text live into the target app while speaking; unchecked = type once after dictation ends",
    "勾选后电脑开机登录 Windows 自动启动本程序（写入当前用户启动项，不需要管理员权限）。\n取消勾选即移除启动项。":
        "Checked = start this program automatically at Windows login (current-user Run key, no admin needed).\n"
        "Unchecking removes the startup entry.",
    "设置开机启动失败：%s": "Failed to enable start with Windows: %s",
    "模型切换失败": "Model switch failed",
    "部分唤醒词模型不支持": "Some wake words are not supported by the model",
    "以下唤醒词模型暂不支持（已保存但不生效）：":
        "The model does not support these wake words yet (saved but inactive): ",
    "\n\n可用：我说 / isay / 喵喵（可在输入框选一个或自己输入）。":
        "\n\nAvailable: 我说 / isay / 喵喵 (pick one or type your own).",

    # ---- 浮窗右键菜单 ----
    "启用": "Resume",
    "暂停": "Pause",
    "设置": "Settings",
    "重启": "Restart",
    "VT·语音输入法 · 已暂停（右键「暂停/启用」切换）":
        "VT·Voice Input · paused (right-click to pause/resume)",
    "VT·语音输入法 · 听写中可用": "VT·Voice Input · ready to dictate",

    # ---- 字幕设置 ----
    "字体：": "Font:",
    "字号：": "Size:",
    "加粗": "Bold",
    "颜色：": "Color:",
    "字幕预览：你好世界 123": "Subtitle preview: Hello world 123",
    "选择字幕颜色": "Choose subtitle color",

    # ---- 手机连接 ----
    "电脑地址：": "PC address: ",
    "打开手机「手机麦克风」→ 点「扫码配对」→ 扫上方二维码，\n手机连上后本窗口会自动关闭。":
        "On the phone: open the phone mic app → tap \"Scan to pair\" → scan the QR code above.\n"
        "This window closes automatically once the phone connects.",
    "配对成功，手机已连接，正在接收音频": "Paired. Phone connected, receiving audio",

    # ---- 声纹注册 ----
    "请清晰、自然朗读以下句子（每段 %d 秒，共 %d 段）：":
        "Please read the sentence below clearly and naturally (%d s per clip, %d clips):",
    "开始录音（%d 秒）": "Start recording (%d s)",
    "完成注册": "Finish registration",
    "取消（清除已录）": "Cancel (clear recordings)",
    "● 正在录音… 第 %d 段（请清晰朗读）": "● Recording… clip %d (please read clearly)",
    "%d 段已录齐，点「完成注册」": "%d clips recorded, click \"Finish registration\"",
    "%d / %d 段已录（每段 %d 秒）\n请朗读上方文本，避免环境噪声":
        "%d / %d clips recorded (%d s each)\nRead the text above in a quiet environment",
    "录音无效": "Invalid recording",
    "该段无效（语音过短或设备异常），请重录":
        "Clip invalid (too short or device error). Please record again.",
    "\n听写前将验证说话人身份。": "\nSpeaker identity will be verified before dictation.",
    "声纹注册失败": "Voiceprint registration failed",
    "声纹注册成功（%d 段均值）": "Voiceprint registered (%d clips averaged)",
    "有效片段不足 %d 段（%d 段）": "Not enough valid clips: need %d, got %d",
    "明天我要采购打印机墨水，还要去超市买点水果和蔬菜。":
        "Tomorrow I will buy printer ink, and also go to the supermarket to buy some fruit and vegetables.",

    # ---- 同音字白名单窗口 ----
    "词语": "Word",
    "拼音": "Pinyin",
    "加入时间": "Added",
    "来源": "Source",
    "同音字是语音输入法的共性问题。把常写错的字加进白名单，"
    "识别出同音字时一律优先用这里的写法（长词优先，同长度后加入的优先）。\n"
    "例：加了「重新」后，说出来的「冲薪 / 中芯」都会变成「重新」。":
        "Homophones are a common issue for voice input. Add frequently miswritten words here; "
        "homophone results prefer this spelling (longer words first; later additions first at equal length).\n"
        "Example: after adding a word, its homophone misrecognitions become this word.",
    "输入一个或多个词，用逗号/斜杠/空格分隔，如：重新，麦克风 / 声纹":
        "Enter one or more words separated by comma/slash/space, e.g. 重新，麦克风 / 声纹",
    "加入": "Add",
    "粘贴剪贴板": "Paste clipboard",
    "把剪贴板里的词（空格/逗号/换行分隔）一次加入":
        "Add all words from the clipboard (space/comma/newline separated)",
    "共 0 词": "0 words",
    "共 %d 词": "%d words",
    "删除所选": "Delete selected",
    "全部清除": "Clear all",
    "批量导入…": "Import…",
    "从 txt 文件导入：一行一个或多个词": "Import from a txt file: one or more words per line",
    "导出…": "Export…",
    "导出成 txt 便于备份或编辑": "Export to txt for backup or editing",
    "没有可加入的词（需是纯词，含标点的会被拆开或忽略）":
        "No words to add (must be plain words; punctuation is split or ignored)",
    "已加入 %d 个新词，共 %d 词": "Added %d new word(s), %d total",
    "这些词都已存在（或含标点被忽略），未新增": "All words already exist (or ignored); nothing added",
    "剪贴板里没有内容": "Clipboard is empty",
    "粘贴加入 %d 个新词": "Pasted %d new word(s)",
    "（其余已存在）": " (others already exist)",
    "，共 %d 词": ", %d total",
    "先在表格里选中要删的词": "Select the words to delete in the table first",
    "已删除 %d 个词": "Deleted %d word(s)",
    "确定清空全部 %d 个词？\n（词表文件仍在用户数据目录，可用记事本查看）":
        "Clear all %d words?\n(The list file remains in the user data folder and can be opened with Notepad)",
    "已清空": "Cleared",
    "选择词表文件": "Choose word list file",
    "文本文件 (*.txt);;所有文件 (*)": "Text files (*.txt);;All files (*)",
    "批量导入": "Batch import",
    "导出词表": "Export word list",
    "文本文件 (*.txt)": "Text files (*.txt)",
    "读取失败：%s": "Read failed: %s",
    "导入完成，新增 %d 个词": "Import complete: %d new word(s)",
    "导出失败：%s": "Export failed: %s",
    "已导出 %d 词 → %s": "Exported %d word(s) → %s",

    # ---- 硬件检测 ----
    "硬件检测 · 模型适配建议": "Hardware check · Model recommendations",
    "<b>硬件检测 · 判断模型适配并给出建议</b>": "<b>Hardware check · Model fit and recommendations</b>",
    "应用建议": "Apply recommendations",
    "硬件信息": "Hardware info",
    "CPU": "CPU",
    "核心数": "Cores",
    "%d 核": "%d cores",
    "内存": "Memory",
    "未知": "Unknown",
    "未知 CPU": "Unknown CPU",
    "（可用 %s）": " (%s free)",
    "模型盘剩余": "Models disk free",
    "剩余 %s": "free %s",
    "综合等级": "Overall grade",
    "（评分 %d）": "(score %d)",
    "模型开关适配": "Model switch fit",
    "当前": "Now",
    "建议": "Recommended",
    "内存 / 说明": "Memory / Notes",
    "中英双语": "Bilingual zh+en",
    "中文默认": "Chinese default",
    "基本识别（必需）": "Basic ASR (required)",
    "必需，不可关": "Required, cannot be disabled",
    " · 模型": " · model",
    "✓ 开": "✓ On",
    "— 关": "— Off",
    "高配": "High",
    "中配": "Medium",
    "低配": "Low",
    "双语模型，CPU 稍高；纯中文可用 zh-int8 更省": "Bilingual model, a bit more CPU; Chinese-only can use zh-int8 to save resources",
    "标点恢复": "Punctuation",
    "自动补逗号句号；285MB 大模型，低内存易不足": "Adds commas/periods; 285 MB model, may run short of memory",
    "语义指令": "Semantic commands",
    "语音指令识别（bge-small-zh）": "Voice command classification (bge-small-zh)",
    "KWS 唤醒词模型，体积小": "KWS wake-word model, small footprint",
    "说话人验证；需先注册声纹": "Speaker verification; requires a registered voiceprint",
    "低配（内存/核心偏弱）：建议只保留<b>基本语音识别</b>，关闭标点/语义/唤醒/声纹，把内存与 CPU 让给核心转写。":
        "Low (weak memory/cores): keep only <b>basic speech recognition</b>; turn off punctuation/semantics/wake/voiceprint and give memory & CPU to core transcription.",
    "中配：建议开启<b>识别 + 语义 + 唤醒</b>；关闭高内存<b>标点恢复</b>（285MB）与<b>声纹</b>，中英混合按当前设置保留。":
        "Medium: enable <b>recognition + semantics + wake</b>; turn off the heavy <b>punctuation</b> model (285 MB) and <b>voiceprint</b>; bilingual stays as currently set.",
    "高配（内存/核心充足）：可<b>全部开启</b>（识别+双语+语义+标点+唤醒+声纹）。":
        "High (plenty of memory/cores): turn on <b>everything</b> (recognition + bilingual + semantics + punctuation + wake + voiceprint).",
    "提示：改动在「文件→设置」可见；模型加载于启动时，应用后建议重启程序完全生效。":
        "Note: changes are visible in File → Settings; models load at startup, so restart the program to apply.",
    "保存失败": "Save failed",
    "已应用": "Applied",
    "已按硬件建议更新模型开关配置。\n重启程序后完全生效（模型加载于启动时）。":
        "Model switch configuration updated as recommended.\nRestart the program to apply (models load at startup).",

    # ---- 更新提示 ----
    "发现新版本": "New version available",
    "立即升级": "Upgrade now",
    "暂不升级": "Later",
    "发现新版本 v%s\n当前版本 v%s\n\n是否立即升级？（自动下载安装，完成后自动重启）":
        "New version v%s available\nCurrent version v%s\n\nUpgrade now? (downloads, installs and restarts automatically)",
    "正在下载新版本…": "Downloading new version…",
    "下载完成，准备安装…": "Download complete, preparing to install…",
    "正在退出并安装…": "Exiting and installing…",
    "无可用更新源": "No update source available",
    "version.json 缺少下载地址": "version.json is missing the download URL",
    "sha256 校验失败，已删除下载文件": "sha256 check failed; downloaded file deleted",
    "强制更新失败：%s": "Force update failed: %s",
    "升级失败：%s": "Upgrade failed: %s",

    # ---- 使用手册 ----
    "使用手册 · VT 语音输入法": "User manual · VT Voice Input",
    "使用手册": "User manual",
    "目录": "Contents",
    "显示全部": "Show all",
    "VT 语音输入法": "VT Voice Input",
    "版本 %s · 使用手册": "Version %s · User manual",
    "版本 %s ｜ 激活快捷键 %s ｜ 唤醒词 %s": "Version %s  |  Hotkeys %s  |  Wake words %s",
    "左侧目录可快速跳转到任意章节。": "Use the contents on the left to jump to any section.",
    "激活快捷键": "activation hotkey",
    "1. 快速上手": "1. Quick start",
    "2. 输入源": "2. Input sources",
    "3. 识别设置": "3. Recognition settings",
    "3.1 同音字白名单": "3.1 Homophone whitelist",
    "4. 中英混合输入": "4. Chinese-English mixed input",
    "5. 快捷键与唤醒": "5. Hotkeys & wake word",
    "6. 输出选项": "6. Output options",
    "7. 声纹识别": "7. Voiceprint",
    "8. 常见问题": "8. FAQ",
    "9. 数据与文件位置": "9. Data & file locations",
    "程序常驻后台：开机自启，任务栏/浮窗上有一个话筒图标，双击可打开本界面。":
        "Runs in the background: starts with Windows; a mic icon in the tray/floating window; double-click it to open this window.",
    "按 %s（默认 F3）开始/再次按下停止听写；文字自动输入到当前光标所在的输入框。":
        "Press %s (default F3) to start, press again to stop dictation; text is typed into the focused input box.",
    "说唤醒词「我说」+ 内容，可不用按键直接开始（勾选「启用语音唤醒」后生效）。":
        "Say the wake word (default 我说) followed by your content to start without a key (enable voice wake first).",
    "先点一下要输入文字的窗口（输入框/聊天框），保证焦点在它上面，再开始说。":
        "Click the target window (input box / chat box) first so it has focus, then speak.",
    "最简单的用法：点一下输入框 → 按 F3 → 说话 → 再按 F3（或说完停顿自动结束）。":
        "Quickest use: click the input box → press F3 → speak → press F3 again (or pause to auto-finish).",
    "第一排互斥勾选：本机mic / 手机 / 网络 三选一，勾一个自动取消另两个。":
        "The first row is mutually exclusive: PC mic / Phone / Network — checking one unchecks the others.",
    "本机mic：直接用电脑的麦克风。": "PC mic: use the computer microphone directly.",
    "手机：勾选后输入音源从手机来——手机连上后说话，文字注入本机（手机经网络 WS 推流）。":
        "Phone: audio comes from the phone — speak after the phone connects and text is typed here (phone streams over WS).",
    "网络：接收网络音频流（WebSocket 端口 8090）注入文字，本机不采集麦克风。":
        "Network: receive network audio (WebSocket port 8090) and type text; the local mic is not used.",
    "适合远程/异地语音输入：别的电脑把音频经 WS 推过来，本机识别后注入当前输入框；新机器只需装好本程序并勾选此项即可当接收端。":
        "Great for remote input: another PC pushes audio over WS; this PC recognizes and types it. A new machine only needs this program with this option checked to act as a receiver.",
    "连手机：": "Connecting a phone:",
    "点界面上的「手机端安装」按钮（或 文件 → 手机扫码安装）→ 手机扫二维码下载 APK。":
        "Use File → Install via QR code → scan the QR code on the phone to download the APK.",
    "装好后手机与电脑在同一局域网，勾选「手机」即可用声音输入（「手机」与「网络」同为一路音源，勾哪个都行）。":
        "After installing, keep the phone and PC on the same LAN and check Phone to dictate (Phone and Network share the same audio source; either works).",
    "多个源同时采集会互相打架，程序已做互斥；若发现识别混乱，请只保留一个。":
        "Multiple sources would conflict; the program makes them exclusive. If recognition looks confused, keep only one.",
    "语音识别模型：大 / 小。大模型更准，小模型更快、更省资源。":
        "Speech model: large / small. Large is more accurate; small is faster and lighter.",
    "精度：int8（快）/ fp32（准）。机器不卡就先选 int8。":
        "Precision: int8 (fast) / fp32 (accurate). Choose int8 unless the machine is idle.",
    "语义指令：识别「发送/删除/换行/回车/取消」这类口语指令并自动执行。":
        "Semantic commands: recognizes spoken commands like send/delete/newline/enter/cancel and executes them.",
    "标点恢复：自动补逗号、句号、问号。": "Punctuation: automatically adds commas, periods and question marks.",
    "语音播报：识别结果用电脑声音读一遍（方便确认）。":
        "Voice feedback: reads the recognized text aloud with the PC voice (for confirmation).",
    "同音字白名单：识别出同音字时优先用白名单里的写法（见下节）。":
        "Homophone whitelist: homophone results prefer the whitelist spelling (see next section).",
    "追求准确率：大模型 + fp32；追求速度：小模型 + int8。":
        "For accuracy: large model + fp32; for speed: small model + int8.",
    "同音字是所有语音输入法的通病（「重新」→「冲薪」、「在」→「再」）。":
        "Homophones are a common problem for all voice input methods.",
    "把常写错的词加进白名单：入口在设置里的「同音字白名单」组，或 文件 → 同音字白名单。":
        "Add frequently miswritten words to the whitelist: the Homophone whitelist group in settings, or File → Homophone whitelist.",
    "词表是**活的**：可随时加入 / 删除 / 批量导入 / 导出，改动立即生效。":
        "The list is live: add / delete / batch import / export anytime; changes apply immediately.",
    "规则：同音优先，长词优先；同长度后加入的优先（如 在/再 都在表里时取后加的那个）。":
        "Rules: homophones first, longer words first; at equal length, later additions win.",
    "词表存在用户数据目录 vt_whitelist.json，重装软件/系统都保留，也能用记事本直接编辑。":
        "The list is stored in the user data folder as vt_whitelist.json; it survives reinstalls and can be edited with Notepad.",
    "别把「在/再、的/地」这类常用虚词加进白名单——那是全局强制替换，会把本来正确的也改错。白名单适合专有名词和专业术语。":
        "Don't add common function words (e.g. 在/再) to the whitelist — it is a global forced replacement and would break correct text. Use it for proper nouns and terminology.",
    "勾选「双语」后启用中英双语模型，能识别中文里夹的英文/数字；不勾只识中文。":
        "Check Chinese+English to use the bilingual model, which recognizes English/numbers inside Chinese; unchecked = Chinese only.",
    "英文、数字会自动去掉与中文之间的空格，直接紧贴（如「到over时」「这个max9814很好」）。":
        "Spaces between English/numbers and Chinese are removed (e.g. 到over时, 这个max9814很好).",
    "英文单词之间、英文与数字之间的空格**保留**（如 hello world、note 14）。":
        "Spaces between English words and between letters and digits are **kept** (e.g. hello world, note 14).",
    "全角英文自动转半角小写（如 Ｍａｘ → max）。": "Full-width English is converted to half-width lowercase (e.g. Ｍａｘ → max).",
    "逐个念字母数字（m a x 九八幺四）会自动拼成代码 max9814。":
        "Spelling letters and digits one by one (m a x 九八幺四) is joined into a code like max9814.",
    "你念的": "You say",
    "输入出来的": "Typed as",
    "激活快捷键：默认 F3，可按成别的键（如 F9、Ctrl+Alt+Space）。":
        "Activation hotkey: default F3; can be set to another key (e.g. F9, Ctrl+Alt+Space).",
    "唤醒词：默认「我说」，可改任意中文词（空格分隔可多个）。":
        "Wake word: default 我说; can be changed to any Chinese word (space separated, multiple allowed).",
    "「启用语音唤醒」勾选后，说唤醒词即开始听写，不用按键。":
        "With Enable voice wake checked, saying the wake word starts dictation without a key.",
    "语音结束后延时：说完后补多少秒静音再结束识别。":
        "Tail silence: how many seconds of silence after speech before ending recognition.",
    "延时": "Delay",
    "效果": "Effect",
    "3.0 秒（默认）": "3.0 s (default)",
    "最稳，末尾字基本不会丢": "Safest, last character rarely lost",
    "2.5 秒": "2.5 s",
    "更快，尾字仍完整，推荐": "Faster, last character still complete (recommended)",
    "2.0 秒": "2.0 s",
    "最快档，个别短句末尾字可能丢": "Fastest; some short phrases may lose the last character",
    "实测低于 2.5 秒会丢末尾字（如「请试试这个」只剩「请试试」），所以这里下限设为 2.0 秒。":
        "Below 2.5 s the last character can be lost in testing, so the minimum is 2.0 s.",
    "流式输出：勾选后边说边把文字实时打进目标程序；不勾则说完一次性注入。":
        "Live output: checked = type text live while speaking; unchecked = type once after finishing.",
    "听写结束自动回车：识别结束后自动按一次回车。": "Press Enter after dictation: press Enter once when recognition ends.",
    "字幕：勾选后在屏幕上叠加显示实时识别文字（字幕设置可改字体/字号/颜色）。":
        "Subtitles: checked = overlay live recognized text on screen (font/size/color in Subtitle settings).",
    "打长文建议开「流式输出」，看得到实时结果，错了也能马上按停止。":
        "For long text, turn on Live output so you see results live and can stop immediately if wrong.",
    "勾选「声纹识别」后，程序会在开始听写前先录 3 秒声音验证是不是你本人。":
        "With Voiceprint checked, the program records 3 seconds before dictation to verify it is you.",
    "从未注册过就勾选 → 自动弹出「声纹注册」窗口，照着朗读 3 段即可完成注册。":
        "If never registered, checking opens the Voiceprint register window; read 3 clips to register.",
    "已注册 → 勾选直接启用（不弹窗），状态标记显示 ✓。":
        "If registered, checking enables it directly (no dialog); the status mark shows ✓.",
    "文件 → 声纹注册：已注册时会先弹确认框，点「是」才重新注册并覆盖旧声纹；点「否」保留原来的。":
        "File → Voiceprint register: if registered, asks first; Yes re-registers and overwrites, No keeps the old one.",
    "声纹数据保存在用户数据目录的 vt_speaker.json，重装软件不会丢。":
        "Voiceprint data is stored in vt_speaker.json in the user data folder and survives reinstalls.",
    "<b>末尾字丢了</b>：把「语音结束后延时」调到 2.5~3.0 秒。":
        "<b>Last character lost</b>: set Tail silence to 2.5~3.0 s.",
    "<b>快捷键没反应</b>：换一个不冲突的键（F3 常被其他软件占用）；程序必须在后台运行（浮窗存在）。":
        "<b>Hotkey not working</b>: choose a non-conflicting key (F3 is often taken); the program must be running in the background.",
    "<b>识别不准</b>：换「大模型 + fp32」，中英混合记得勾「双语」。":
        "<b>Inaccurate recognition</b>: use large model + fp32; check Chinese+English for mixed input.",
    "<b>有杂音/环境吵</b>：用「网络」（手机/远程麦离嘴近）一些，或换个安静位置。":
        "<b>Noisy environment</b>: use Network (phone/remote mic closer to your mouth) or move somewhere quieter.",
    "<b>升级版本</b>：点界面下方的「强制更新」按钮，自动检查→下载→安装→重启。":
        "<b>Upgrading</b>: use File → Force update to check → download → install → restart automatically.",
    "<b>卸载不干净</b>：卸载后若还有残留注册表/目录，可用清理工具清一遍。":
        "<b>Leftovers after uninstall</b>: clean remaining registry keys/folders with a cleanup tool.",
    "程序与模型：安装目录（如 D:\\VoiceType）及其 models\\ 子目录。":
        "Program and models: the install folder (e.g. D:\\VoiceType) and its models\\ subfolder.",
    "用户数据：安装目录**同级**的 VoiceType_Data 目录（如 D:\\VoiceType_Data），"
    "里面是配置 vt_config.json、声纹 vt_speaker.json、日志 logs\\。":
        "User data: a VoiceType_Data folder **next to** the install folder (e.g. D:\\VoiceType_Data) containing vt_config.json, vt_speaker.json and logs\\.",
    "重装软件只覆盖安装目录，**不会**删数据；重装系统（C 盘重装）若程序装在 D 盘，数据也在 D 盘 → 保留。":
        "Reinstalling only overwrites the install folder and **never** deletes data; if the program is on D:, data also lives on D: and survives a C: reinstall.",
    "建议把程序装到非系统盘（如 D 盘），这样重装系统也不丢配置和声纹。":
        "Install on a non-system drive (e.g. D:) so configuration and voiceprint survive a system reinstall.",

    # ---- 首次使用下载模型弹窗 ----
    "首次使用 · 下载语音模型": "First run · Download speech model",
    "<b>首次使用需要下载语音模型</b>": "<b>First run: download speech model</b>",
    "复制地址": "Copy address",
    "跳过（降级运行）": "Skip (degraded)",
    "开始下载": "Start download",
    "取消下载": "Cancel download",
    "正在取消…": "Cancelling…",

    # ---- 杂项 ----
    "失败": "Failed",
    "（校验中）": " (verifying)",
    "无法获取模型清单（HTTP %s）：%s": "Cannot fetch model manifest (HTTP %s): %s",
    "无法连接模型服务器：%s\n地址：%s": "Cannot connect to model server: %s\nAddress: %s",
    "模型清单格式错误：%s": "Invalid model manifest format: %s",
    "下载失败（HTTP %s）：%s": "Download failed (HTTP %s): %s",
    "下载失败：%s\n地址：%s": "Download failed: %s\nAddress: %s",
    "文件大小不符：期望 %d 字节，实际 %d 字节": "File size mismatch: expected %d bytes, got %d bytes",
    "压缩包路径非法：%s": "Illegal archive path: %s",
    "模型文件不完整（缺少 %s），请重试": "Model files incomplete (missing %s), please retry",
    "未配置模型服务器地址（models_base_url）": "No model server URL configured (models_base_url)",
    "模型服务器清单里没有：%s": "Not found in model server manifest: %s",
    "%s 校验失败（sha256 不匹配），请重试": "%s verification failed (sha256 mismatch), please retry",
    "（分卷 %d/%d）": " (part %d/%d)",
    "（合并中）": " (assembling)",
    "下载已中止": "Download aborted",
    "%s 校验失败（分卷 %d sha256 不匹配），请重试": "%s verification failed (part %d sha256 mismatch), please retry",
    "    约 %d MB": "    ~%d MB",

    # ---- ESP32 设置 ----
    "ESP32 连接设置": "ESP32 connection settings",
    "连接方式": "Connection",
    "ESP32 无线麦 IP 地址（ESP32-S3 热点模式下一般为 192.168.0.50）":
        "ESP32 wireless mic IP (typically 192.168.0.50 in ESP32-S3 hotspot mode)",
    "ESP32 TCP 推流端口（固件 W1 默认 8080）": "ESP32 TCP streaming port (firmware W1 default 8080)",
    "测试连接": "Test connection",
    "用当前 IP/端口尝试连接 ESP32（2 秒超时），连接后立即断开。\n"
    "只检测连通性，不影响下方常驻采集线程。":
        "Try connecting to ESP32 with the current IP/port (2 s timeout), then disconnect immediately.\n"
        "Only checks connectivity; does not affect the capture thread below.",
    "启用状态：": "Status:",
    "IP 地址：": "IP address:",
    "端口 / 测试：": "Port / test:",
    "噪音检测": "Noise detection",
    "环境噪音降噪（谱减，用采样到的噪音频谱）": "Ambient noise reduction (spectral subtraction using sampled noise profile)",
    "勾选后，音频先经现有带通+软门降噪，再按「采样环境噪音」得到的噪音频谱做谱减降噪。\n"
    "未采样时勾选无效（提示请先采样）。默认关闭，无副作用。":
        "When checked, audio goes through the existing bandpass+soft-gate denoise, then spectral subtraction using the noise profile from Sample ambient noise.\n"
        "Has no effect until a profile is sampled (a prompt reminds you). Off by default, no side effects.",
    "采样环境噪音(3s)": "Sample ambient noise (3 s)",
    "从当前激活音源（ESP32/本机mic）采样约 3 秒环境噪音，计算噪音频谱并保存到用户数据目录。\n"
    "采样期间音频不会喂给识别（避免误识别），完成后可开启上方「环境噪音降噪」。":
        "Samples ~3 s of ambient noise from the active source (ESP32/PC mic), computes the noise profile and saves it to the user data folder.\n"
        "Audio is not fed to recognition during sampling; afterwards you can enable Ambient noise reduction above.",
    "状态：": "Status:",
    "启用中（主界面已勾选「ESP32麦」）": "Enabled (ESP32 mic checked in the main window)",
    "未启用（请到主界面勾选「ESP32麦」）": "Disabled (check ESP32 mic in the main window)",
    "检测中…": "Testing…",
    "连接超时（%s:%s 无响应）": "Connection timed out (%s:%s not responding)",
    "连接被拒绝（%s:%s）": "Connection refused (%s:%s)",
    "无法解析主机 %s": "Cannot resolve host %s",
    "连接失败: %s": "Connection failed: %s",
    "测试异常: %s: %s": "Test error: %s: %s",
    "未连接": "Disconnected",
    "已连接": "Connected",
    "测试连接成功（连通性正常）": "Connection test succeeded (reachable)",
    "常驻采集已连接 ESP32": "Capture connected to ESP32",
    "常驻采集未连接（可点「测试连接」手动检测）": "Capture not connected (click Test connection to check)",
    "已采样（可开启上方降噪）": "Sampled (noise reduction can be enabled above)",
    "未采样": "Not sampled",
    "环境噪音降噪": "Ambient noise reduction",
    "已开启环境噪音降噪，但尚未采样噪音频谱。\n\n"
    "请先点击「采样环境噪音(3s)」获取噪音频谱，否则降噪暂不生效。":
        "Ambient noise reduction is on, but no noise profile has been sampled yet.\n\n"
        "Click Sample ambient noise (3 s) first; otherwise noise reduction has no effect.",
    "采集中…": "Sampling…",
    "采样失败（音源无数据）": "Sampling failed (no audio data)",
    "采样环境噪音": "Sample ambient noise",
    "采样失败：音源无数据或采样超时。\n请确认已选择有效音源（ESP32麦/本机mic）且正在采集。":
        "Sampling failed: no audio data or timed out.\nMake sure a valid source (ESP32 mic / PC mic) is selected and capturing.",
    "已采样(底噪 %s dBFS)": "Sampled (noise floor %s dBFS)",
    "环境噪音采样完成（约 3 秒）。\n\n底噪：%s dBFS\n\n"
    "已保存噪音频谱，可勾选「环境噪音降噪」启用谱减降噪。":
        "Ambient noise sampled (~3 s).\n\nNoise floor: %s dBFS\n\n"
        "Noise profile saved; check Ambient noise reduction to enable spectral subtraction.",

    # ---- 使用手册补充 ----
    "<b>目录</b>": "<b>Contents</b>",
    "这个 max9814 很好": "This max9814 is good",
    "这个max9814很好": "这个max9814很好",
    "到 over 时": "到 over 时",
    "到over时": "到over时",
    "note 14（英文与数字间空格保留）": "note 14 (space between letter and digit kept)",
    "m a x 九八幺四": "m a x 九八幺四",
}


def tr(text):
    """按当前语言返回文案；英文界面用英文，否则中文。"""
    if language() == "en":
        return EN.get(text, text)
    return text


def tr2(zh, en):
    """双语标签：中文界面「中文（English）」，英文界面「English（中文）」。

    用于「其他设置」「英文界面」等关键入口：满屏中文时英文用户也能一眼看懂并切到英文。
    """
    if language() == "en":
        return f"{en}（{zh}）"
    return f"{zh}（{en}）"

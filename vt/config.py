# -*- coding: utf-8 -*-
"""配置管理：读取/保存 vt_config.json，含默认值。"""
import json
import threading
from dataclasses import dataclass, field, asdict

from . import paths


@dataclass
class Config:
    # 输入源：mic（本机麦克风）/ phone（网络 WS 音频流，本机不采集）/ esp32（ESP32 无线麦）
    input_source: str = "mic"
    # phone 源下的 UI 入口（2026-12-31）："phone"=第一排「手机」勾 / "net"=「网络」勾。
    # 二者底层完全相同（手机/远程电脑经 WS 8090 推流），仅设置页显示哪个勾选框。
    phone_via: str = "net"
    voice_feedback: bool = False   # 语音播报：识别结束朗读文本（Windows SAPI）
    voiceprint_enabled: bool = False  # 声纹识别：听写前验证说话人身份（3D-Speaker）
    subtitle_enabled: bool = False    # 字幕：兔头上方透明浮窗实时显示识别文字
    subtitle_font: str = "Microsoft YaHei UI"  # 字幕字体
    subtitle_size: int = 10                    # 字幕字号
    subtitle_color: str = "#ffffff"            # 字幕文字颜色（16进制）
    subtitle_bold: bool = False                # 字幕加粗

    # 全局快捷键：可同时注册多个「按住说话」键（如 F2,F3,F4），某软件冲突时可
    # 立即改用另一键，不必重进设置重设（2026-12-28）。hotkey_toggle 保留为旧
    # 单键字段（兼容旧配置），实际以 hotkey_toggles 列表为准。
    hotkey_toggle: str = "F3"
    hotkey_toggles: list = field(default_factory=lambda: ["F3"])
    hotkey_alt: str = "F3"

    # 唤醒词（KWS），空格分隔；实际识别由模型 keywords.txt 决定（本机已含 我说/isay/喵喵/vt）
    # 2026-11-13：真实语音实测 vt 认不出（只有"我说"能唤醒），按用户决定用回"我说"，vt 以后再说
    wake_words: list = field(default_factory=lambda: ["我说"])

    # 快捷键是否启用；KWS 是否启用
    enable_hotkey: bool = True
    enable_kws: bool = True

    # 流式 ASR 参数
    asr_num_threads: int = 2
    asr_enable_endpoint: bool = True
    asr_rule1: float = 2.4   # 首条静音 2.4s 判定端点
    asr_rule2: float = 1.2   # 有内容后静音 1.2s 判定端点
    asr_rule3: float = 20.0  # 最长语句 20s
    # 模型选择（用户可控）：目录名见 paths.ASR_MODELS；accurate=False 用 int8（快），True 用 fp32（准）
    asr_model: str = ""      # 空 = paths.ASR_DEFAULT_MODEL（大模型·准确优先）
    asr_accurate: bool = False
    # 中英混合：勾选后识别中英文混合输入（切换用双语 zh-en 模型，纯中文模型识别不了英文）
    bilingual: bool = False

    # 语音结束后延时秒数（finish 补的尾静音，用户界面可调）：
    # 960ms 流式模型需 ≥2.5s 尾静音才能把最后一块完整解码（末尾字不丢，实测
    # 2026-11-20 "请试试这个" 缺"个"复现：1.5s 只 dec=1，≥2.5s 才出尾字）。
    # 调大 → 尾字更稳但结束略慢；调小 → 更快但个别短句尾字可能丢。默认 3.0s 留余量。
    tail_silence_seconds: float = 3.0

    # KWS 参数
    kws_threshold: float = 0.25
    kws_score: float = 1.5
    kws_num_threads: int = 2

    # 音频采集
    sample_rate: int = 16000
    device: str = ""          # 空=系统默认麦克风
    chunk_ms: int = 40        # 音频块大小(ms)，流式
    # 麦克风预放大增益（弱麦补偿，2026-11-22）：本机板载 ALC897 信号峰值仅
    # -22~-26dBFS，识别引擎在弱信号下易乱猜（重复词/幻觉字母）。>1 放大。
    # 例：5.0 ≈ +14dB。默认 1.0（不放大）；弱麦用户在 vt_config.json 设值。
    mic_gain: float = 1.0
    # 音频降噪（弱麦补偿，2026-11-22）：带通（高通120Hz+低通5500Hz）削掉麦克风
    # 低频底噪与高频宽带噪声，软噪声门压静音段噪声。实测弱麦 SNR 从 10dB 提到
    # 28dB（ASR 在低 SNR 下会幻觉出非规整重复）。False 可回退到仅 mic_gain。
    denoise_enabled: bool = True

    # 文本注入
    inject_method: str = "paste"  # paste(剪贴板+Ctrl+V) / type(键盘模拟)
    inject_enter_on_finish: bool = False  # 听写结束是否自动回车
    live_inject: bool = True      # 实时增量注入引擎开关（内部，保留默认 True）
    live_inject_ui: bool = False # 流式输出复选框（用户可见）：True 才启用边说边注入

    # 语义指令（bge 语义分类：发送/删除/换行/回车/空格/取消）
    semantic_enabled: bool = True

    # 标点恢复（sherpa-onnx 离线 CT-Transformer，识别文本补逗号/句号/问号）
    punct_enabled: bool = True

    # 同音字白名单（活的词表：同音时优先用白名单里的写法，可随时增删）
    whitelist_enabled: bool = True     # 同音字白名单纠错
    whitelist_tone_match: bool = False  # 声调一致（True=只有声调也相同才替换）
    # 同长度同音候选（在/再、重/从）的取舍：recency=后加入的优先，lexicographic=字符排序靠后优先
    whitelist_cand_mode: str = "recency"

    # 浮窗
    overlay_enabled: bool = True
    overlay_bottom_ratio: float = 0.78  # 屏幕垂直位置比例
    overlay_auto_hide: bool = True
    # 暂停状态（2026-11-27）：右键菜单「暂停」持久化，重启后仍暂停；
    # 保留「暂停时按快捷键/手机自动恢复」行为（engine._on_listen_req）。
    paused: bool = False

    # WebSocket 服务端（手机音频流）
    ws_enabled: bool = True
    ws_port: int = 8090

    # ESP32 无线麦（阶段 D）：电脑端主动连接 ESP32 推流
    # 固件 W1 双模式（2026-12-14）：station 连路由器静态 IP 192.168.0.50（默认），
    # AP 兜底 HearingAid-Mic 192.168.4.1（无路由器时，改此值即可）。
    esp32_host: str = "192.168.0.50"
    esp32_port: int = 8080

    # 8091 内置下载页（扫码装电脑端；手机 APK 统一走阿里云 OSS 直链，/vt-phone.apk 仅局域网备用）
    http_enabled: bool = True
    http_port: int = 8091

    # 环境噪音谱减降噪（2026-12-16 任务书：采样环境噪音 3s + 谱减降噪）
    noise_denoise_enabled: bool = False   # 环境噪音降噪开关（默认关，用户显式开启）
    noise_profile_path: str = ""          # 空 = 用户数据目录 noise_profile.npz（与 vt_config.json 同级）

    # 显示
    show_partial: bool = True  # 实时字幕显示部分结果

    # 窗口几何（QByteArray base64，记忆窗口大小/位置）
    win_geometry: str = ""   # 主窗口（双击话筒打开，设置界面）
    dlg_geometry: str = ""   # 设置对话框（文件→设置）

    # 轻量安装包：模型服务器地址（首次使用下载大模型用；留空则读环境变量 VT_MODELS_URL）
    models_base_url: str = ""
    # 按需下载（2027-01-01）：用户在首次下载/设置里选择「暂不下载」的可选模型目录名（避免重复提示）
    models_skipped: list = field(default_factory=list)

    # 更新源 base（开发阶段内网自用）：留空则用公网 OSS（保留技术流程，为以后推广准备）。
    # 内网部署设为 http://<内网站点IP>:80（如 http://192.168.0.105:80），
    # 自动更新/强制更新即从内网站点下载最新版，不走公网 OSS，避免拉到旧版降级。
    update_base_url: str = ""

    # 开机自动检查更新：启动数秒后静默检查内网/官网 version.json，发现新版弹窗提示。
    # 文件菜单「开机检查新版本」可开关（默认关闭；True=启动后自动检查，False=仅手动「强制更新」）。
    auto_check_update: bool = False

    # 开机启动（2026-12-21）：勾选后写 HKCU\\Software\\Microsoft\\Windows\\
    # CurrentVersion\\Run（值名 VTVoiceType），登录 Windows 自动启动本程序。
    # 实际写注册表由 vt/autostart.py 负责；启动时 main.py 调 repair() 自愈。
    autostart: bool = False

    # 界面语言（2027-01-01 双语开关）：""=跟随系统，'zh'=中文，'en'=English。
    # 设置页「其他设置」的「英文界面」复选框写入；启动时 i18n.apply_config(cfg) 生效。
    ui_lang: str = ""

    # 保存到 JSON
    def save(self, path=None):
        path = path or paths.CONFIG_PATH
        with threading.Lock():
            with open(path, "w", encoding="utf-8") as f:
                json.dump(asdict(self), f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path=None):
        path = path or paths.CONFIG_PATH
        cfg = cls()
        if path.exists():
            try:
                # utf-8-sig：容错 UTF-8 BOM。外部工具（记事本/PowerShell Set-Content）
                # 可能写入带 BOM 的 JSON，用 utf-8 会 json.load 抛错回退默认配置，
                # 导致 autostart/punct 等设置意外失效（2026-12-31 thinkpad 实测）。
                with open(path, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
                for k, v in data.items():
                    if hasattr(cfg, k):
                        setattr(cfg, k, v)
                # 多快捷键迁移（2026-12-28）：旧配置只有 hotkey_toggle 单键、
                # 没有 hotkey_toggles → 用单键补全列表，保证多键逻辑能读到。
                if "hotkey_toggles" not in data or not cfg.hotkey_toggles:
                    cfg.hotkey_toggles = [cfg.hotkey_toggle]
                # live_inject 是内部引擎开关（设计上恒为默认 True，用户可见开关
                # 是 live_inject_ui）。2026-12-03：旧配置残留 false 导致「流式输出」
                # 复选框勾选无效，加载时强制复位，只认 live_inject_ui。
                cfg.live_inject = True
            except Exception as e:
                print(f"[config] 读取失败，使用默认配置: {e}")
        return cfg

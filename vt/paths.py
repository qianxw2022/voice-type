# -*- coding: utf-8 -*-
"""路径解析：项目根、模型、配置、日志。

开发态：PC_DIR = 源码 pc/ 目录。
打包态（PyInstaller onedir）：PC_DIR = 可执行文件所在目录（{app}\），
models/、资源文件/、配置、日志 都在 exe 旁边，不进 _internal。
（参考 saymore paths.py：打包后 PROJECT_ROOT = exe 所在目录）
"""
import os
import sys
from pathlib import Path

# 开发态：本文件在 pc/vt/paths.py -> 上级为 pc/
_PACKAGE_DIR = Path(__file__).resolve().parent

if getattr(sys, "frozen", False):
    # PyInstaller 打包：PC_DIR = 可执行文件所在目录（不是 _internal）
    PC_DIR = Path(sys.executable).resolve().parent
else:
    PC_DIR = _PACKAGE_DIR.parent

PROJECT_DIR = PC_DIR.parent          # voice_type（仅开发态有意义）
DOCS_DIR = PROJECT_DIR / "docs"

# 模型目录：固定放 C:\model（C盘根目录），与程序安装目录分离。
# 2026-12-29 用户要求：模型与程序分开安装，重装/升级软件不删除、不覆盖模型。
# 旧版模型放 {app}\models（安装目录内），重装会被 Inno [UninstallDelete] 删掉；
# 新版统一放 C:\model，独立于安装目录，重装永不触碰。
# 可用环境变量 VT_MODELS_DIR 覆盖（测试/多份模型时用）
_models_env = os.environ.get("VT_MODELS_DIR", "").strip()
if _models_env:
    MODELS_DIR = Path(_models_env)
else:
    MODELS_DIR = Path("C:/model")

# ---- 用户数据目录：重装软件/重装系统都保留 ----
# 声纹/配置/日志曾放安装目录（PC_DIR={app}），重装更新或手动删目录会丢；
# 后移 %APPDATA%（重装软件保留，但重装系统（C盘重装）会丢）。
# 现改为**安装目录同级**（如 D:\VoiceType → D:\VoiceType_Data）：
#   - 重装软件：Inno 只覆盖 {app}=D:\VoiceType，不碰 D:\VoiceType_Data → 保留
#   - 重装系统（C盘重装）：数据在 D 盘（非系统盘）→ 保留
# 用户机器程序装在 D 盘；若装系统盘（C），数据也在系统盘（重装系统仍丢，建议装数据盘）。
def _user_dir():
    if getattr(sys, "frozen", False):
        # 安装版：安装目录同级（如 D:\VoiceType → D:\VoiceType_Data）
        try:
            return PC_DIR.with_name(PC_DIR.name + "_Data")
        except Exception:
            pass
    # 开发态：%APPDATA%\VoiceType
    base = os.environ.get("APPDATA", "").strip() or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "VoiceType"

USER_DIR = _user_dir()

# 配置文件（用户数据目录，重装软件/系统都保留）
CONFIG_PATH = USER_DIR / "vt_config.json"

# 声纹注册数据（用户数据目录，重装软件/系统都保留）——speaker.SPEAKER_STORE 引用此常量
SPEAKER_STORE = USER_DIR / "vt_speaker.json"

# 同音字白名单（用户数据目录，可随时增删；重装软件/系统都保留）
# ——vt.whitelist.WHITELIST 使用此常量
WHITELIST_PATH = USER_DIR / "vt_whitelist.json"

# 日志目录（用户数据目录，重装软件/系统都保留）
LOG_DIR = USER_DIR / "logs"

# 资源目录
RESOURCE_DIR = PC_DIR / "资源文件"


def ensure_dirs():
    for d in (LOG_DIR, RESOURCE_DIR, MODELS_DIR):
        try:
            d.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            print(f"[paths] 创建目录失败 {d}: {e}")
    # 首次运行：把旧位置（安装目录 PC_DIR / %APPDATA%）的用户数据迁移到用户数据目录
    migrate_user_data()
    # 首次运行新版：若 C:\model 无模型，从旧位置（{app}\models 等）迁移模型过来（避免重下）
    migrate_models()


def migrate_models():
    r"""若 C:\model 无任何模型，则从旧位置复制模型过来（一次性迁移）。

    旧版模型放安装目录 {app}\models，重装会被 Inno [UninstallDelete] 删除。
    新版统一放 C:\model（与安装目录分离），重装永不触碰。这里做一次性迁移，
    让已有安装/开发构建升级后不用重下大模型。
    """
    try:
        if MODELS_DIR.is_dir() and any(MODELS_DIR.iterdir()):
            return  # C:\model 已有模型，不动（重装/升级不覆盖）
        # 候选旧位置：安装目录 {app}\models；开发构建 pc\models（=PC_DIR.parent.parent/models）
        cands = [PC_DIR / "models", PC_DIR.parent.parent / "models"]
        import shutil
        for old in cands:
            try:
                if not (old.is_dir() and any(old.iterdir())):
                    continue
                MODELS_DIR.mkdir(parents=True, exist_ok=True)
                for item in old.iterdir():
                    if not item.is_dir():
                        continue
                    dst = MODELS_DIR / item.name
                    if dst.exists():
                        continue
                    shutil.copytree(item, dst)
                    print(f"[paths] 迁移模型: {item} -> {dst}")
                if any(MODELS_DIR.iterdir()):
                    return
            except Exception as e:
                print(f"[paths] 模型迁移失败 {old}: {e}")
    except Exception as e:
        print(f"[paths] 模型迁移异常: {e}")


def migrate_user_data():
    r"""首次运行新版：把旧位置用户数据迁移到当前用户数据目录。

    背景（2026-11-16）：声纹/配置曾存 {app}\（安装目录，重装丢）；后移 %APPDATA%\VoiceType
    （重装软件保留，重装系统丢）；现改安装目录同级（如 D:\VoiceType_Data，重装系统也保留）。
    依次检查旧位置（安装目录 → %APPDATA%），若旧位置有数据且新位置无，则复制迁移（保留旧文件兜底）。
    """
    import shutil
    _apdata = None
    try:
        base = os.environ.get("APPDATA", "").strip()
        if base:
            _apdata = Path(base) / "VoiceType"
    except Exception:
        pass
    old_roots = [PC_DIR, _apdata] if _apdata else [PC_DIR]
    for root in old_roots:
        for name in ("vt_config.json", "vt_speaker.json"):
            src = root / name
            dst = USER_DIR / name
            try:
                if src.exists() and not dst.exists():
                    shutil.copy2(src, dst)
                    print(f"[paths] 迁移用户数据: {src} -> {dst}")
            except Exception as e:
                print(f"[paths] 迁移失败 {src}: {e}")


def log_path():
    return LOG_DIR / "vt.log"


def model_dir():
    """返回 ASR/KWS 模型目录。"""
    return MODELS_DIR


def find_model(subdir):
    """返回 models/<subdir> 目录，不存在返回 None。"""
    d = MODELS_DIR / subdir
    return d if d.is_dir() else None


# ---- ASR 模型注册表（多模型可选，用户运行时可切换）----
# 目录名 -> 显示名（UI 下拉展示）；显示名 = 目录名（确切名称，便于用户识别具体模型）
ASR_MODELS = [
    ("sherpa-onnx-streaming-zipformer-zh-14M-2023-02-23",
     "中文 · 快速版（14M，2023）"),
    ("sherpa-onnx-streaming-zipformer-zh-int8-2025-06-30",
     "中文 · 准确版（2025）"),
    ("sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05",
     "中英双语 · 高识别率（2026 流式）"),
    ("sherpa-onnx-streaming-zipformer-en-2023-02-21",
     "English · Streaming (2023)"),
]
# 默认模型：准确优先（大模型 zh-int8-2025）
ASR_DEFAULT_MODEL = "sherpa-onnx-streaming-zipformer-zh-int8-2025-06-30"
# 中英混合（bilingual zh-en）：识别中英文混合输入；勾选「中英混合」时使用（纯中文模型识别不了英文）
# x-asr-960ms-streaming 2026-06-05：官方最新流式双语模型（2026年，替换旧的 2023-02-20 版，识别率更高）
# 注意：必须用 960ms-streaming 流式版；同名的 2026-06-03 标准版是非流式模型，sherpa-onnx 无法流式加载
ASR_BILINGUAL_MODEL = "sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05"

# 英文流式模型（国际版：英语识别；zh 模型识别不了英文，en 模型识别英文）
ASR_ENGLISH_MODEL = "sherpa-onnx-streaming-zipformer-en-2023-02-21"

ASR_TOKENS = "tokens.txt"


def default_asr_model():
    """默认模型：英文系统自动用英文流式模型，否则用中文准确版（国际版 2026-12-28）。"""
    try:
        from .i18n import language
        if language() == "en":
            return ASR_ENGLISH_MODEL
    except Exception:
        pass
    return ASR_DEFAULT_MODEL


def list_asr_models():
    """返回 [(目录名, 显示名)]，只列出 models/ 下实际存在的模型。"""
    out = []
    for name, disp in ASR_MODELS:
        if (MODELS_DIR / name).is_dir():
            out.append((name, disp))
    return out


def _pick_model_file(d, kind, accurate):
    """在模型目录中探测 <kind>*.onnx（encoder/decoder/joiner）。

    accurate=True 优先 fp32（文件名不含 .int8.），False 优先 int8（含 .int8.）。
    若指定精度无对应文件，回退到该 kind 任一文件（不报错）。
    """
    cands = sorted(d.glob(kind + "*.onnx"))
    if not cands:
        return ""
    if accurate:
        for c in cands:
            if ".int8." not in c.name:
                return c
        return cands[0]
    for c in cands:
        if ".int8." in c.name:
            return c
    return cands[0]


def asr_paths(model_name=None, accurate=None, bilingual=False):
    """按模型名 + 精度返回 ASR 文件路径。

    model_name: 模型目录名（None 用默认大模型）
    accurate:   True=优先 fp32（更准），False=优先 int8（更快更省内存）
    bilingual:  True=强制用中英双语 zh-en 模型（识别中英文混合输入），忽略 model_name。
    不同模型的 encoder/decoder/joiner 文件名可能不同，统一按目录探测。
    """
    if bilingual:
        name = ASR_BILINGUAL_MODEL
    else:
        name = model_name or default_asr_model()
    d = MODELS_DIR / name
    if not d.is_dir():
        # 回退：第一个存在的模型
        avail = list_asr_models()
        if avail:
            d = MODELS_DIR / avail[0][0]
        else:
            raise FileNotFoundError(f"ASR 模型目录不存在: {d}")
    enc = _pick_model_file(d, "encoder", bool(accurate))
    dec = _pick_model_file(d, "decoder", True)   # decoder 始终 fp32 优先
    joi = _pick_model_file(d, "joiner", bool(accurate))
    if not enc or not dec or not joi:
        raise FileNotFoundError(f"ASR 模型文件不完整: {d} (enc={enc}, dec={dec}, joi={joi})")
    bpe_vocab = d / "bpe.vocab"
    return {
        "tokens": str(d / ASR_TOKENS),
        "encoder": str(enc),
        "decoder": str(dec),
        "joiner": str(joi),
        "bpe_vocab": str(bpe_vocab) if bpe_vocab.exists() else "",
    }


# ---- KWS 模型（zh-en 3M，中英唤醒词）----
KWS_MODEL_DIR = "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
KWS_ENCODER = "encoder-epoch-13-avg-2-chunk-8-left-64.int8.onnx"
KWS_DECODER = "decoder-epoch-13-avg-2-chunk-8-left-64.onnx"
KWS_JOINER = "joiner-epoch-13-avg-2-chunk-8-left-64.int8.onnx"
KWS_TOKENS = "tokens.txt"
KWS_KEYWORDS = "keywords.txt"


def kws_paths():
    d = MODELS_DIR / KWS_MODEL_DIR
    return {
        "tokens": str(d / KWS_TOKENS),
        "encoder": str(d / KWS_ENCODER),
        "decoder": str(d / KWS_DECODER),
        "joiner": str(d / KWS_JOINER),
        "keywords": str(d / KWS_KEYWORDS),
    }


# ---- 标点恢复模型（离线 CT-Transformer，中英）----
PUNCT_MODEL_DIR = "sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12"
PUNCT_MODEL = "model.onnx"


def punct_model_path():
    """返回标点模型 model.onnx 路径；不存在返回 None。"""
    f = MODELS_DIR / PUNCT_MODEL_DIR / PUNCT_MODEL
    return f if f.exists() else None


# ---- 说话人声纹模型（3D-Speaker ERes2Net 中文 16k，来自语音代办项目）----
SPK_MODEL_DIR = "sherpa-onnx-spk-eres2net-zh"
SPK_MODEL = "spk.eres2net.onnx"


def speaker_model_path():
    """返回声纹模型 spk.eres2net.onnx 路径；不存在返回 None。"""
    f = MODELS_DIR / SPK_MODEL_DIR / SPK_MODEL
    return f if f.exists() else None


def icon_path():
    """返回存在的 app_ico.ico 路径（找不到返回第一个候选，由调用方判 exists）。

    frozen 搜索顺序（遵循图标规则）：exe目录/资源文件 -> _internal/资源文件 -> _internal。
    """
    cands = [RESOURCE_DIR / "app_ico.ico"]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        cands += [
            exe_dir / "_internal" / "资源文件" / "app_ico.ico",
            exe_dir / "_internal" / "app_ico.ico",
        ]
    for c in cands:
        if c.exists():
            return c
    return cands[0]

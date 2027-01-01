# -*- coding: utf-8 -*-
"""模型管理：检测缺失 + 从模型服务器下载/校验/解压。

背景（轻量安装包方案）：
  安装包只含程序，不含大模型。首次启动时按当前配置算出需要哪些模型，
  在用户确认后从 models_base_url 下载 zip，校验 sha256 后解压到 models/<目录名>。
  下载支持断点续传（HTTP Range；服务器不支持 Range 时自动从头下）。

模型清单（models_manifest.json，由 gen_models_dist.py 生成）：
  {
    "version": 1,
    "models": {
      "<目录名>": {"file": "<目录名>.zip", "size": 123, "sha256": "...",
                   "title": "...", "checks": ["tokens.txt", "encoder*.onnx", ...],
                   "chunks": [{"file": "<目录名>.zip.001", "size": 83886080, "sha256": "..."}, ...]}
    }
  }
  可选字段 chunks：分卷下载（如 Gitee 发行版附件单文件上限 100MB），逐卷校验后按序
  拼接成原 zip 再做整体 sha256 校验；无 chunks 时按旧逻辑下载 <base>/<file>。
"""
import hashlib
import json
import os
import shutil
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import paths
from .i18n import tr

MANIFEST_NAME = "models_manifest.json"
_DL_DIR_NAME = ".downloads"
_CHUNK = 256 * 1024
_CHUNK_WORKERS = max(1, min(8, int(os.environ.get("VT_CHUNK_WORKERS", "4") or 4)))  # 分卷并发数


class Cancelled(Exception):
    """用户取消下载。"""


@dataclass(frozen=True)
class ModelSpec:
    key: str                 # models/ 下的目录名（也是 manifest 的键）
    title: str               # 显示名
    checks: tuple            # 必备文件 glob（缺一即视为不完整）
    approx_mb: int = 0       # 约占用（zip 大小，用于提示）
    essential: bool = False  # True=缺了程序无法运行（仅 ASR）
    note: str = ""           # 用途说明


# 模型注册表：目录名与 paths.py 中的常量保持一致
REGISTRY = {
    # ---- ASR ----
    "sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05": ModelSpec(
        key="sherpa-onnx-x-asr-960ms-streaming-zipformer-transducer-zh-en-int8-2026-06-05",
        title="语音识别 · 中英双语（2026 流式）",
        checks=("tokens.txt", "encoder*.onnx", "decoder*.onnx", "joiner*.onnx"),
        approx_mb=163,
        essential=True,
        note="中英混合识别",
    ),
    "sherpa-onnx-streaming-zipformer-zh-int8-2025-06-30": ModelSpec(
        key="sherpa-onnx-streaming-zipformer-zh-int8-2025-06-30",
        title="语音识别 · 中文准确版（2025）",
        checks=("tokens.txt", "encoder*.onnx", "decoder*.onnx", "joiner*.onnx"),
        approx_mb=160,
        essential=True,
        note="纯中文识别",
    ),
    "sherpa-onnx-streaming-zipformer-zh-14M-2023-02-23": ModelSpec(
        key="sherpa-onnx-streaming-zipformer-zh-14M-2023-02-23",
        title="语音识别 · 中文快速版（14M）",
        checks=("tokens.txt", "encoder*.onnx", "decoder*.onnx", "joiner*.onnx"),
        approx_mb=77,
        essential=True,
        note="纯中文识别（体积小）",
    ),
    "sherpa-onnx-streaming-zipformer-en-2023-02-21": ModelSpec(
        key="sherpa-onnx-streaming-zipformer-en-2023-02-21",
        title="语音识别 · 英文流式（2023）",
        checks=("tokens.txt", "encoder*.onnx", "decoder*.onnx", "joiner*.onnx"),
        approx_mb=45,
        essential=True,
        note="纯英文识别（国际版）",
    ),
    # ---- 唤醒 ----
    "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20": ModelSpec(
        key="sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20",
        title="唤醒词 · 中英（3M）",
        checks=("tokens.txt", "encoder*.onnx", "decoder*.onnx", "joiner*.onnx", "keywords.txt"),
        approx_mb=8,
        note="语音唤醒",
    ),
    # ---- 标点 ----
    "sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12": ModelSpec(
        key="sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12",
        title="标点恢复 · 中英",
        checks=("model.onnx",),
        approx_mb=285,
        note="自动补逗号句号",
    ),
    # ---- 语义 ----
    "bge-small-zh": ModelSpec(
        key="bge-small-zh",
        title="语义指令 · bge-small-zh",
        checks=("model.onnx", "tokenizer.json"),
        approx_mb=23,
        note="语音指令识别",
    ),
    # ---- 声纹 ----
    "sherpa-onnx-spk-eres2net-zh": ModelSpec(
        key="sherpa-onnx-spk-eres2net-zh",
        title="声纹识别 · ERes2Net 中文",
        checks=("spk.eres2net.onnx",),
        approx_mb=38,
        note="说话人验证",
    ),
}


# ---------------------------------------------------------------- 配置解析
def resolve_base_url(cfg=None):
    """模型服务器地址，优先级：config.models_base_url > 环境变量 VT_MODELS_URL > 程序目录 models_url.txt。"""
    url = ""
    if cfg is not None:
        url = (getattr(cfg, "models_base_url", "") or "").strip()
    if not url:
        url = os.environ.get("VT_MODELS_URL", "").strip()
    if not url:
        f = paths.PC_DIR / "models_url.txt"
        if f.is_file():
            try:
                for line in f.read_text(encoding="utf-8-sig").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#"):
                        url = line
                        break
            except Exception:
                pass
    return url.rstrip("/")


def required_specs(cfg):
    """按当前配置算出需要哪些模型（顺序固定，便于展示）。"""
    keys = []
    if getattr(cfg, "bilingual", False):
        keys.append(paths.ASR_BILINGUAL_MODEL)
    else:
        keys.append(cfg.asr_model or paths.default_asr_model())
    if getattr(cfg, "punct_enabled", False):
        keys.append(paths.PUNCT_MODEL_DIR)
    if getattr(cfg, "semantic_enabled", False):
        keys.append("bge-small-zh")
    if getattr(cfg, "enable_kws", False):
        keys.append(paths.KWS_MODEL_DIR)
    if getattr(cfg, "voiceprint_enabled", False):
        keys.append(paths.SPK_MODEL_DIR)

    out = []
    for k in keys:
        spec = REGISTRY.get(k)
        if spec is not None and spec not in out:
            out.append(spec)
    return out


# ---------------------------------------------------------------- 缺失检测
def spec_dir(spec):
    return paths.MODELS_DIR / spec.key


def is_present(spec):
    """目录存在且所有必备文件都在 → 视为已安装。"""
    d = spec_dir(spec)
    if not d.is_dir():
        return False
    for pat in spec.checks:
        if not any(d.glob(pat)):
            return False
    return True


def required_missing(cfg):
    """当前配置需要、但本地缺失（或损坏）的全部模型（不忽略 models_skipped）。"""
    return [s for s in required_specs(cfg) if not is_present(s)]


def missing_specs(cfg):
    """返回当前配置下缺失（或损坏）的模型列表（排除用户已选「暂不下载」的）。"""
    skipped = set(getattr(cfg, "models_skipped", None) or [])
    return [s for s in required_specs(cfg) if s.key not in skipped and not is_present(s)]


def total_mb(specs):
    return sum(s.approx_mb for s in specs)


# ---------------------------------------------------------------- 网络/校验
def manifest_url(base_url):
    return f"{base_url.rstrip('/')}/{MANIFEST_NAME}"


def entry_link(base_url, entry):
    """模型手动下载地址：整包为直链；分卷时返回发行版页面地址（可逐个下载分卷）。"""
    base = (base_url or "").rstrip("/")
    entry = entry or {}
    if entry.get("chunks"):
        if "/releases/download/" in base:
            return base.replace("/releases/download/", "/releases/tag/")
        return manifest_url(base)
    fname = entry.get("file") or ""
    return f"{base}/{fname}" if fname else ""


def fetch_manifest(base_url, timeout=20):
    url = manifest_url(base_url)
    req = Request(url, headers={"User-Agent": "voice_type/1.0"})
    try:
        with urlopen(req, timeout=timeout) as resp:
            data = resp.read()
    except HTTPError as e:
        raise RuntimeError(tr("无法获取模型清单（HTTP %s）：%s") % (e.code, url)) from e
    except URLError as e:
        raise RuntimeError(tr("无法连接模型服务器：%s\n地址：%s") % (e.reason, base_url)) from e
    try:
        return json.loads(data.decode("utf-8"))
    except Exception as e:
        raise RuntimeError(tr("模型清单格式错误：%s") % url) from e


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def free_space_mb(path):
    try:
        return shutil.disk_usage(str(path)).free // (1024 * 1024)
    except Exception:
        return -1


def _dl_dir():
    d = paths.MODELS_DIR / _DL_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- 下载
def _download_file(url, dest, expected_size=0, on_bytes=None, cancel=None):
    """下载到 dest（支持 .part 断点续传）。返回实际字节数。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if expected_size and have > expected_size:
        part.unlink()
        have = 0

    headers = {"User-Agent": "voice_type/1.0"}
    if have:
        headers["Range"] = f"bytes={have}-"
    req = Request(url, headers=headers)
    try:
        resp = urlopen(req, timeout=30)
    except HTTPError as e:
        if e.code == 416 and have:
            # 已经下完（服务器认为 Range 越界）
            if expected_size and have == expected_size:
                os.replace(part, dest)
                return have
            part.unlink()
            have = 0
            resp = urlopen(Request(url, headers={"User-Agent": "voice_type/1.0"}), timeout=30)
        else:
            raise RuntimeError(tr("下载失败（HTTP %s）：%s") % (e.code, url)) from e
    except URLError as e:
        raise RuntimeError(tr("下载失败：%s\n地址：%s") % (e.reason, url)) from e

    status = getattr(resp, "status", 200)
    if status != 206:      # 服务器不支持 Range → 从头写
        have = 0
    mode = "ab" if have else "wb"
    done = have
    with open(part, mode) as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            chunk = resp.read(_CHUNK)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if on_bytes:
                on_bytes(done)
    resp.close()

    if expected_size and done != expected_size:
        raise RuntimeError(tr("文件大小不符：期望 %d 字节，实际 %d 字节") % (expected_size, done))
    os.replace(part, dest)
    return done


def _install_zip(zip_path, spec, cancel=None):
    """解压到临时目录 → 校验 → 原子替换 models/<key>。"""
    tmp = _dl_dir() / (spec.key + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)

    tmp_root = tmp.resolve()
    try:
        with zipfile.ZipFile(zip_path) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                target = (tmp / name).resolve()
                # 防目录穿越
                if tmp_root not in target.parents and target != tmp_root:
                    raise RuntimeError(tr("压缩包路径非法：%s") % name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, _CHUNK)
                if cancel is not None and cancel.is_set():
                    raise Cancelled()

        lack = [p for p in spec.checks if not any(tmp.glob(p))]
        if lack:
            raise RuntimeError(tr("模型文件不完整（缺少 %s），请重试") % ", ".join(lack))

        target = spec_dir(spec)
        backup = paths.MODELS_DIR / (spec.key + ".old")
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        if target.exists():
            os.replace(target, backup)
        try:
            os.replace(tmp, target)
        except OSError:
            shutil.move(str(tmp), str(target))
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)


def download_and_install(specs, base_url, on_progress=None, cancel=None):
    """下载并安装一批模型。

    on_progress(done_bytes, total_bytes, label)
    cancel: threading.Event
    返回已安装的 spec 列表；失败抛 RuntimeError。
    """
    base_url = (base_url or "").rstrip("/")
    if not base_url:
        raise RuntimeError(tr("未配置模型服务器地址（models_base_url）"))
    if not specs:
        return []

    manifest = fetch_manifest(base_url)
    entries = manifest.get("models") or {}
    jobs = []
    for spec in specs:
        entry = entries.get(spec.key)
        if not entry:
            raise RuntimeError(tr("模型服务器清单里没有：%s") % spec.key)
        jobs.append((spec, entry))

    total = sum(int(e.get("size") or 0) for _, e in jobs)
    base_done = 0
    installed = []

    for spec, entry in jobs:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        fname = entry.get("file") or f"{spec.key}.zip"
        size = int(entry.get("size") or 0)
        zip_path = _dl_dir() / fname
        chunks = entry.get("chunks") or []
        if len(chunks) == 1 and not chunks[0].get("url") and chunks[0].get("file") in (None, fname):
            chunks = []  # 单卷等价于整包直链

        def _report(n, _base=base_done, _label=spec.title):
            if on_progress:
                on_progress(_base + n, total, tr(_label))

        if chunks:
            # 分卷下载（如 Gitee 发行版附件单文件上限 100MB）：多卷并发下载 + 逐卷校验，再按序拼接成原 zip
            nch = len(chunks)
            stop = threading.Event()

            class _Flag:
                def is_set(self):
                    return stop.is_set() or (cancel is not None and cancel.is_set())

            prog = {i: 0 for i in range(1, nch + 1)}
            plock = threading.Lock()

            def _creport(idx, n, clabel):
                if on_progress:
                    with plock:
                        prog[idx] = n
                        d = base_done + sum(prog.values())
                    on_progress(d, total, clabel)

            def _chunk_job(idx, c):
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                if stop.is_set():
                    raise RuntimeError(tr("下载已中止"))
                cfile = c.get("file") or f"{fname}.{idx:03d}"
                curl = c.get("url") or f"{base_url}/{cfile}"
                csize = int(c.get("size") or 0)
                cpath = _dl_dir() / cfile
                clabel = tr(spec.title) + tr("（分卷 %d/%d）") % (idx, nch)
                _download_file(curl, cpath, csize,
                               on_bytes=lambda n, _i=idx, _l=clabel: _creport(_i, n, _l),
                               cancel=_Flag())
                cwant = (c.get("sha256") or "").lower()
                if cwant and sha256_file(cpath) != cwant:
                    cpath.unlink(missing_ok=True)
                    raise RuntimeError(tr("%s 校验失败（分卷 %d sha256 不匹配），请重试")
                                       % (tr(spec.title), idx))
                return csize

            workers = min(_CHUNK_WORKERS, nch)
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = [ex.submit(_chunk_job, idx, c) for idx, c in enumerate(chunks, 1)]
                for f in as_completed(futs):
                    try:
                        f.result()
                    except Exception:
                        stop.set()
                        for g in futs:
                            g.cancel()
                        if cancel is not None and cancel.is_set():
                            raise Cancelled()
                        raise
            cdone = sum(prog.values())
            if on_progress:
                on_progress(base_done + cdone, total, tr(spec.title) + tr("（合并中）"))
            assembling = _dl_dir() / (fname + ".join")
            with open(assembling, "wb") as out_f:
                for idx, c in enumerate(chunks, 1):
                    cfile = c.get("file") or f"{fname}.{idx:03d}"
                    with open(_dl_dir() / cfile, "rb") as in_f:
                        shutil.copyfileobj(in_f, out_f, _CHUNK)
            os.replace(assembling, zip_path)
            for idx, c in enumerate(chunks, 1):
                cfile = c.get("file") or f"{fname}.{idx:03d}"
                cpath = _dl_dir() / cfile
                if cpath != zip_path:
                    cpath.unlink(missing_ok=True)
        else:
            url = f"{base_url}/{fname}"
            _download_file(url, zip_path, size, on_bytes=_report, cancel=cancel)

        want = (entry.get("sha256") or "").lower()
        if want:
            if on_progress:
                on_progress(base_done + size, total, tr(spec.title) + tr("（校验中）"))
            got = sha256_file(zip_path)
            if got != want:
                zip_path.unlink(missing_ok=True)
                raise RuntimeError(tr("%s 校验失败（sha256 不匹配），请重试") % tr(spec.title))

        _install_zip(zip_path, spec, cancel=cancel)
        zip_path.unlink(missing_ok=True)
        installed.append(spec)
        base_done += size
        if on_progress:
            on_progress(base_done, total, tr(spec.title))

    return installed


def cleanup_partials():
    """清掉下载残留（.part/.tmp），可在启动时调用。"""
    d = paths.MODELS_DIR / _DL_DIR_NAME
    if not d.is_dir():
        return
    for p in d.iterdir():
        try:
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink()
        except Exception:
            pass

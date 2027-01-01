# -*- coding: utf-8 -*-
"""本地声纹验证（说话人识别）——从语音代办项目 SpeakerVerification.java 移植到 PC 端。

模型：sherpa-onnx SpeakerEmbeddingExtractor + 3D-Speaker ERes2Net 中文 16k
     （models/sherpa-onnx-spk-eres2net-zh/spk.eres2net.onnx，约 38MB）。
注册：连录 3 段 10s 语音 → 提取 3 个 embedding → 均值归一化 → owner 声纹
     Base64 存入 pc/vt_speaker.json。
验证：听写前录 VERIFY_SEC 语音 → 提取 embedding → 与 owner 余弦相似度
     ≥ SIM_THRESHOLD(0.5) 判定为本人；未注册/未加载 → 闸门关闭（放行）。
"""
import base64
import json
import os
import threading
import time
import wave

import numpy as np

from . import paths

SAMPLE_RATE = 16000
REGISTER_SEC = 10        # 注册每段录音时长（秒）
MIN_SEGMENTS = 3         # 注册最少段数
SIM_THRESHOLD = 0.4      # 余弦相似度阈值。2026-11-24：0.5→0.4。
                         # 3D-Speaker 官方推荐 0.5，但那是针对高质量音频；本机弱麦
                         # 说话音量小（rms≈0.002-0.005，-48dBFS），声纹 embedding 提取
                         # 质量天然偏低，实测本人相似度仅 0.472（临界），0.5 会误拒本人。
                         # 降到 0.4：本人(0.472)通过，非本人通常仍 <0.35，可区分。
REGISTER_SCRIPT = "明天我要采购打印机墨水，还要去超市买点水果和蔬菜。"
VERIFY_SEC = 3.0         # 听写前验证音频时长（秒）：长语音 embedding 更稳定，
                         # 环境人声与 owner 区分度更高（短音频易误判）。
                         # 2026-11-24：5.0→3.0。声纹验证与「按住说话」共用一段音频，
                         # 5 秒太久（用户按住说话常常不到 5 秒就松开，验证凑不满、话也丢了）；
                         # 3 秒已满足 _compute_embedding 的 ≥2s 要求。
VERIFY_RMS_MIN = 0.002   # 验证音频能量门限（float32 RMS，≈ -54dBFS）：
                         # 低于此 = 静音/环境底噪 → 直接拒绝听写（不放进 ASR）。
                         # 2026-11-24：0.008→0.002。2026-11-23 已把听写停顿阈值 PAUSE_RMS_THRESH
                         # 和降噪软门下限 _GATE_TH_MIN 都降到 0.002（本机弱麦正常说话 RMS
                         # 实测仅 0.0039~0.0044，原 0.008/0.015 会把整句语音误判为静音），
                         # 唯独这里的声纹验证门限漏改，导致语音(0.004)永远过不了 0.008 →
                         # 声纹验证永远判「静音/底噪」→ 听写永远被拒绝（用户：声纹识别打开
                         # 以后语音输入法不能动作）。降到 0.002 后：语音 0.004 可越过，
                         # 底噪(~0.001) 仍在下方，与听写路径判定一致。

# 存储：%APPDATA%\VoiceType\vt_speaker.json（用户数据目录，重装/更新保留，见 paths.SPEAKER_STORE）
SPEAKER_STORE = paths.SPEAKER_STORE


class SpeakerVerifier:
    """线程安全的声纹验证器（单例）。sherpa-onnx 对象加锁访问。"""

    _instance = None
    _lock = threading.RLock()   # 可重入锁：register_from_wavs 持锁后调 load() 会再次获取（避免死锁）

    def __init__(self):
        self._extractor = None

    @classmethod
    def get(cls):
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    # ===================== 模型加载 =====================

    def load(self):
        """加载声纹模型（幂等）。返回 (ok, msg)。"""
        with self._lock:
            if self._extractor is not None:
                return True, ""
            p = paths.speaker_model_path()
            if not p:
                return False, f"声纹模型不存在: {paths.SPK_MODEL_DIR}"
            try:
                import sherpa_onnx
                cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                    model=str(p), num_threads=2, debug=False, provider="cpu")
                self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
                print(f"[speaker] 声纹模型加载成功 dim={self._extractor.dim}")
                return True, ""
            except Exception as e:
                self._extractor = None
                print(f"[speaker] 声纹模型加载失败: {e}")
                return False, str(e)

    def is_ready(self):
        return self._extractor is not None

    # ===================== 注册 =====================

    def register_from_wavs(self, wav_files):
        """多段 WAV → 计算 owner 声纹并持久化。返回 (ok, msg)。"""
        with self._lock:
            ok, msg = self.load()
            if not ok:
                return False, msg
            vecs = []
            for f in wav_files:
                try:
                    samples = read_wav_float32(f)
                    emb = self._compute_embedding(samples)
                    if emb is not None:
                        vecs.append(np.asarray(emb, dtype=np.float32))
                except Exception as e:
                    print(f"[speaker] 读取/提取失败 {f}: {e}")
            from .i18n import tr
            if len(vecs) < MIN_SEGMENTS:
                return False, tr("有效片段不足 %d 段（%d 段）") % (MIN_SEGMENTS, len(vecs))
            owner = mean_normalize(vecs)
            if owner is None:
                return False, "声纹均值归一化失败"
            self._save_owner(owner, len(vecs))
            print(f"[speaker] owner 声纹注册完成: {len(vecs)} 段均值 dim={len(owner)}")
            return True, tr("声纹注册成功（%d 段均值）") % len(vecs)

    def is_registered(self):
        st = self._load_store()
        return bool(st.get("enabled") and st.get("owner_b64"))

    def registered_segments(self):
        return int(self._load_store().get("n_segments", 0))

    def clear_registration(self):
        st = self._load_store()
        st["enabled"] = False
        st["owner_b64"] = None
        st["n_segments"] = 0
        self._save_store(st)

    # ===================== 验证 =====================

    def verify_audio(self, samples):
        """float32 音频（16k 单声道）→ 是否本人。未注册/未加载 → True（闸门关闭放行）。

        1) 能量门限：静音/环境底噪（RMS < VERIFY_RMS_MIN）→ 拒绝（非本人），
           避免把环境音放进 ASR。
        2) 余弦相似度 ≥ SIM_THRESHOLD 判定本人。
        """
        with self._lock:
            if self._extractor is None:
                return True
            owner = self._load_owner()
            if owner is None:
                return True
            samples = np.asarray(samples, dtype=np.float32)
            # 能量门限：静音/环境底噪直接拒绝（不放进 ASR）
            rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
            if rms < VERIFY_RMS_MIN:
                print(f"[speaker] 声纹验证 rms={rms:.4f} < 门限{VERIFY_RMS_MIN} "
                      f"→ 静音/环境底噪，拒绝")
                return False
            emb = self._compute_embedding(samples)
            if emb is None:
                # 有声音但提取失败（罕见）→ 保守放行，交给 ASR 兜底
                print("[speaker] 声纹验证 无法提取 embedding → 保守放行")
                return True
            sim = cosine_similarity(np.asarray(emb, dtype=np.float32), owner)
            ok = sim >= SIM_THRESHOLD
            print(f"[speaker] 声纹验证 sim={sim:.3f} 阈值={SIM_THRESHOLD} rms={rms:.4f} → "
                  f"{'本人' if ok else '非本人'}")
            return ok

    def verify_wav(self, path):
        return self.verify_audio(read_wav_float32(path))

    # ===================== 内部 =====================

    def _compute_embedding(self, samples):
        """float32 音频 → embedding（list[float]）；语音 <2s 返回 None。"""
        if self._extractor is None or samples.size < SAMPLE_RATE * 2:
            return None
        try:
            stream = self._extractor.create_stream()
            stream.accept_waveform(SAMPLE_RATE, samples.astype(np.float32))
            stream.input_finished()
            if not self._extractor.is_ready(stream):
                return None
            emb = self._extractor.compute(stream)
            return emb
        except Exception as e:
            print(f"[speaker] 提取 embedding 失败: {e}")
            return None

    def _load_owner(self):
        b64 = self._load_store().get("owner_b64")
        if not b64:
            return None
        try:
            raw = base64.b64decode(b64)
            return np.frombuffer(raw, dtype=np.float32).copy()
        except Exception:
            return None

    def _save_owner(self, owner, n):
        raw = np.asarray(owner, dtype=np.float32).tobytes()
        st = self._load_store()
        st["enabled"] = True
        st["owner_b64"] = base64.b64encode(raw).decode("ascii")
        st["n_segments"] = int(n)
        st["ts"] = int(time.time())
        self._save_store(st)

    def _load_store(self):
        try:
            if os.path.isfile(SPEAKER_STORE):
                with open(SPEAKER_STORE, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _save_store(self, st):
        try:
            with open(SPEAKER_STORE, "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[speaker] 保存声纹失败: {e}")


# ===================== 工具函数 =====================

def read_wav_float32(path):
    """读 16k 单声道 int16 WAV → float32 [-1,1]。"""
    with wave.open(path, "rb") as w:
        n = w.getnframes()
        raw = w.readframes(n)
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def mean_normalize(vecs):
    avg = np.zeros_like(vecs[0])
    for v in vecs:
        avg += v / len(vecs)
    n = float(np.sqrt(np.sum(avg * avg)))
    if n < 1e-8:
        return None
    return (avg / n).astype(np.float32)


def cosine_similarity(a, b):
    if a.shape != b.shape:
        return -1.0
    na = float(np.sqrt(np.sum(a * a)))
    nb = float(np.sqrt(np.sum(b * b)))
    if na < 1e-8 or nb < 1e-8:
        return -1.0
    return float(np.sum(a * b) / (na * nb))

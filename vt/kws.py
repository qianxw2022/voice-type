# -*- coding: utf-8 -*-
"""关键词唤醒（KWS）：sherpa-onnx KeywordSpotter。

不做线程——由 engine 的 AudioWorker 线程统一 feed + decode。
支持用户自行设定唤醒词（set_keywords：同步模型 keywords.txt + 重建 spotter）。
"""
import shutil

import numpy as np

import sherpa_onnx as s

from . import paths
from .config import Config


class WakeWordKws:
    # 内置已知唤醒词 → token 序列（模型 keywords.txt 出厂/已支持；中文可用 text2token，
    # 英文（CMU phone）text2token 不支持 → 需内置序列）。vt 为手工验证序列（真实语音实测不认，保留备用）。
    _KNOWN_SEQ = {
        "我说": "w ǒ sh uō",
        "isay": "AY1 S EY1",
        "喵喵": "m iāo m iāo",
        "vt": "V IY1 T IY1",
    }

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._build_spotter()
        self._stream = None

    def _build_spotter(self):
        """（重新）构建 KeywordSpotter，读取最新 keywords.txt。"""
        p = paths.kws_paths()
        self.spotter = s.KeywordSpotter(
            tokens=p["tokens"],
            encoder=p["encoder"],
            decoder=p["decoder"],
            joiner=p["joiner"],
            keywords_file=p["keywords"],
            num_threads=self.cfg.kws_num_threads,
            sample_rate=self.cfg.sample_rate,
            feature_dim=80,
            keywords_score=self.cfg.kws_score,
            keywords_threshold=self.cfg.kws_threshold,
            provider="cpu",
        )

    def start(self):
        """创建常驻监听流。"""
        self._stream = self.spotter.create_stream()

    def feed(self, audio: np.ndarray):
        if self._stream is None or audio.size == 0:
            return
        self._stream.accept_waveform(self.cfg.sample_rate, audio.astype(np.float32))

    def decode_pending(self):
        """解码所有待处理块，返回检测到的唤醒词列表。"""
        if self._stream is None:
            return []
        found = []
        while self.spotter.is_ready(self._stream):
            self.spotter.decode_stream(self._stream)
            kw = self.spotter.get_result(self._stream)
            if kw != "":
                found.append(kw)
                self.spotter.reset_stream(self._stream)
        return found

    def stop(self):
        self._stream = None

    # ---- 用户自行设定唤醒词 ----
    @staticmethod
    def _read_seq_map(kw_path):
        """读取 keywords.txt → {词: token序列}。"""
        m = {}
        try:
            with open(kw_path, encoding="utf-8") as f:
                for l in f.read().splitlines():
                    parts = l.split()
                    if parts and parts[-1].startswith("@"):
                        m[parts[-1][1:]] = " ".join(parts[:-1])
        except Exception:
            pass
        return m

    @staticmethod
    def _text2token(word, tok_path):
        """用 sherpa_onnx.text2token 把**中文**词转成 token 序列字符串。
        仅含 CJK 字符的词才转换（英文 CMU phone 序列 text2token 不支持，且 cjkchar 会错误拆字母）。
        返回 None 表示无法转换。"""
        if not any("\u4e00" <= ch <= "\u9fff" for ch in word):
            return None
        for tt in ("ppinyin", "fpinyin", "cjkchar"):
            try:
                r = s.text2token([word], tok_path, tt)
                if r and r[0]:
                    return " ".join(r[0])
            except Exception:
                continue
        return None

    def set_keywords(self, words):
        """更新唤醒词：让模型 keywords.txt **只包含**这些词（用户自行设定），重建 spotter。

        词序来源：内置已知表（我说/isay/喵喵/vt）→ 现有词表 → text2token（中文）。
        英文新词无法转换 → 记入 unsupported。
        返回 (ok, unsupported_list)。词为空则不改词表（保留现状）。
        """
        p = paths.kws_paths()
        kw_path, tok_path = p["keywords"], p["tokens"]
        existing_seq = dict(self._KNOWN_SEQ)
        existing_seq.update(self._read_seq_map(kw_path))

        new_lines, unsupported = [], []
        for w in words:
            w = w.strip()
            if not w:
                continue
            seq = existing_seq.get(w) or self._text2token(w, tok_path)
            if seq:
                new_lines.append(seq + " @" + w)
            else:
                unsupported.append(w)

        if new_lines:
            try:
                shutil.copyfile(kw_path, kw_path + ".bak")
            except Exception:
                pass
            with open(kw_path, "w", encoding="utf-8") as f:
                f.write("\n".join(new_lines) + "\n")

        # 重建 spotter（加载最新 keywords.txt；即使词表未变也重建，确保生效）
        self.stop()
        self._build_spotter()
        self.start()
        return (len(unsupported) == 0), unsupported

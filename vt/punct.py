# -*- coding: utf-8 -*-
"""标点恢复：sherpa-onnx 离线 CT-Transformer 标点模型（中英）。

流式 ASR 只输出无标点文字，本模块为识别文本补逗号/句号/问号。
模型缺失或加载失败时退化：返回原文本（不破坏中文，不强行加劣质空格）。
"""
import threading

import sherpa_onnx as s

from . import paths


class PunctRestorer:
    """标点恢复器（线程安全：加锁，模型加载一次）。"""

    def __init__(self):
        self._loaded = False
        self._lock = threading.Lock()
        self._punct = None

    @property
    def loaded(self):
        return self._loaded

    def load(self):
        """加载标点模型。幂等。失败返回 False（退化原样输出）。"""
        with self._lock:
            if self._loaded:
                return True
            model_file = paths.punct_model_path()
            if model_file is None:
                print("[punct] 标点模型未找到，标点恢复不可用")
                return False
            try:
                self._punct = s.OfflinePunctuation(s.OfflinePunctuationConfig(
                    model=s.OfflinePunctuationModelConfig(
                        ct_transformer=str(model_file),
                        num_threads=1,
                        provider="cpu",
                    )))
                self._loaded = True
                print("[punct] 标点恢复就绪")
                return True
            except Exception as e:
                print(f"[punct] 标点模型加载失败: {e}")
                return False

    def add(self, text: str) -> str:
        """给无标点文本补标点；不可用时原样返回。"""
        if not self._loaded or not text:
            return text
        with self._lock:
            try:
                return self._punct.add_punctuation(text)
            except Exception as e:
                print(f"[punct] 标点恢复失败: {e}")
                return text


# 模块级单例（懒加载）
_restorer = None


def get_restorer() -> PunctRestorer:
    global _restorer
    if _restorer is None:
        _restorer = PunctRestorer()
    return _restorer

# -*- coding: utf-8 -*-
"""本机麦克风采集（sounddevice，16kHz 单声道）。

回调在 PortAudio 线程执行，必须轻量（只转交，不阻塞）。
"""
import threading

import numpy as np
import sounddevice as sd

from .config import Config


class MicCapture:
    """常驻麦克风采集。

    on_audio(audio: np.float32) 每块回调（16kHz 单声道 [-1,1]）。
    用 set_target() 切换音频路由目标：None（丢弃）/ 'kws' / 'asr'。
    外部通过 on_audio 决定如何处理。
    """

    def __init__(self, cfg: Config, on_audio):
        self.cfg = cfg
        self.on_audio = on_audio
        self._stream = None
        self._lock = threading.Lock()
        self._running = False
        self._active = False  # 是否启用采集（听写或监听时）

    def start(self):
        """启动采集流（常驻）。"""
        blocksize = int(self.cfg.sample_rate * self.cfg.chunk_ms / 1000)
        try:
            self._stream = sd.InputStream(
                samplerate=self.cfg.sample_rate,
                channels=1,
                dtype="float32",
                blocksize=blocksize,
                callback=self._callback,
                device=self.cfg.device or None,
            )
            self._stream.start()
            self._running = True
        except Exception as e:
            print(f"[audio] 启动采集失败: {e}")
            raise

    def set_active(self, active: bool):
        """采集开关：False 时仍采集但丢弃（节省不了资源，用于控制路由）。"""
        self._active = active

    def _callback(self, indata, frames, time_info, status):
        if status:
            pass
        if not self._running or not self._active:
            return
        block = np.asarray(indata[:, 0], dtype=np.float32)
        if block.size == 0:
            return
        try:
            self.on_audio(block)
        except Exception as e:
            print(f"[audio] on_audio error: {e}")

    def stop(self):
        self._running = False
        self._active = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

# -*- coding: utf-8 -*-
"""声纹注册窗口（电脑端）——从语音代办项目 VoicePrintDialog.java 移植到 PySide6。

连录 3 段 10s 16kHz 单声道 int16 WAV（sounddevice 本机麦克风）
→ SpeakerVerifier.register_from_wavs 计算均值 embedding 并持久化。
听写前验证：余弦相似度 ≥ 0.5 才入 ASR（见 engine）。
"""
import threading
import wave

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QMessageBox,
)

from ..config import Config
from .. import speaker as spk
from ..i18n import tr


class VoicePrintDialog(QDialog):
    _done = Signal(bool, str)      # 一段录音完成 (ok, wav_path)
    _reg_done = Signal(bool, str)  # 注册完成 (ok, msg)

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.recorded = []       # list[Path] 已录片段
        self._recording = False
        self._busy = False
        self._reg_dir = None

        self.setWindowTitle(tr("声纹注册"))
        self.setMinimumWidth(420)
        self._build()
        self._done.connect(self._on_seg_done)
        self._reg_done.connect(self._on_reg_done)

    def _build(self):
        # 深色主题（与主界面 #1e1e1e 背景 + 白字协调）；朗读文本黑底白字
        self.setStyleSheet("""
            QDialog { background:#1e1e1e; }
            QLabel { color:#ffffff; }
            QLabel#vp_script { background:#000000; color:#ffffff; border:1px solid #444444;
                               padding:10px; font-size:15px; }
            QPushButton { background:#333333; color:#ffffff; border:1px solid #555555;
                          border-radius:4px; padding:4px 14px; }
            QPushButton:hover { background:#444444; }
            QPushButton:disabled { background:#2a2a2a; color:#888888; }
        """)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        tip = QLabel(tr("请清晰、自然朗读以下句子（每段 %d 秒，共 %d 段）：")
                     % (spk.REGISTER_SEC, spk.MIN_SEGMENTS))
        tip.setWordWrap(True)
        lay.addWidget(tip)

        script = QLabel(tr(spk.REGISTER_SCRIPT))
        script.setObjectName("vp_script")
        script.setWordWrap(True)
        lay.addWidget(script)

        self.msg = QLabel("")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)

        row = QHBoxLayout()
        self.btn_primary = QPushButton(tr("开始录音（%d 秒）") % spk.REGISTER_SEC)
        self.btn_primary.setMinimumHeight(34)
        self.btn_primary.clicked.connect(self._on_primary)
        self.btn_secondary = QPushButton(tr("关闭"))
        self.btn_secondary.setMinimumHeight(34)
        self.btn_secondary.clicked.connect(self._on_secondary)
        row.addStretch(1)
        row.addWidget(self.btn_secondary)
        row.addWidget(self.btn_primary)
        lay.addLayout(row)

        self._refresh()

    # ---- 状态 ----
    def _is_full(self):
        return len(self.recorded) >= spk.MIN_SEGMENTS

    def _refresh(self):
        n = len(self.recorded)
        if self._recording:
            self.msg.setText(tr("● 正在录音… 第 %d 段（请清晰朗读）") % (n + 1))
        elif self._is_full():
            self.msg.setText(tr("%d 段已录齐，点「完成注册」") % n)
        else:
            self.msg.setText(tr("%d / %d 段已录（每段 %d 秒）\n请朗读上方文本，避免环境噪声")
                             % (n, spk.MIN_SEGMENTS, spk.REGISTER_SEC))
        self.btn_primary.setEnabled(not (self._recording or self._busy))
        self.btn_secondary.setEnabled(not (self._recording or self._busy))
        self.btn_primary.setText(tr("完成注册") if self._is_full()
                                 else tr("开始录音（%d 秒）") % spk.REGISTER_SEC)
        self.btn_secondary.setText(tr("取消（清除已录）") if n > 0 else tr("关闭"))

    # ---- 按钮 ----
    def _on_primary(self):
        if self._recording or self._busy:
            return
        if self._is_full():
            self._finish_register()
        else:
            self._record_segment()

    def _on_secondary(self):
        if self._recording or self._busy:
            return
        if self.recorded:
            self._clear_recorded()
        else:
            self.reject()

    def _clear_recorded(self):
        self.recorded = []
        self._refresh()

    # ---- 录音一段 ----
    def _record_segment(self):
        self._recording = True
        self._refresh()
        if self._reg_dir is None:
            import tempfile
            self._reg_dir = tempfile.mkdtemp(prefix="vt_vp_")

        def run():
            import sounddevice as sd
            path = None
            ok = False
            try:
                frames = int(spk.SAMPLE_RATE * spk.REGISTER_SEC)
                dev = self.cfg.device or None
                data = sd.rec(frames, samplerate=spk.SAMPLE_RATE, channels=1,
                              dtype="int16", device=dev)
                sd.wait()
                path = self._reg_dir + f"\\seg_{len(self.recorded)}.wav"
                write_wav_int16(path, data[:, 0], spk.SAMPLE_RATE)
                ok = data.shape[0] > spk.SAMPLE_RATE  # 至少 ~1s
            except Exception as e:
                print(f"[voiceprint] 录音异常: {e}")
                ok = False
            self._done.emit(ok, path or "")

        threading.Thread(target=run, daemon=True).start()

    def _on_seg_done(self, ok, path):
        self._recording = False
        if ok and path:
            from pathlib import Path
            self.recorded.append(Path(path))
        else:
            QMessageBox.warning(self, tr("录音无效"), tr("该段无效（语音过短或设备异常），请重录"))
        self._refresh()

    # ---- 完成注册 ----
    def _finish_register(self):
        self._busy = True
        self._refresh()

        def run():
            verifier = spk.SpeakerVerifier.get()
            ok, msg = verifier.register_from_wavs([str(p) for p in self.recorded])
            self._reg_done.emit(ok, msg)

        threading.Thread(target=run, daemon=True).start()

    def _on_reg_done(self, ok, msg):
        self._busy = False
        if ok:
            QMessageBox.information(self, tr("声纹注册"), msg + tr("\n听写前将验证说话人身份。"))
            self.accept()
        else:
            QMessageBox.warning(self, tr("声纹注册失败"), msg)
            self._refresh()


def write_wav_int16(path, data_int16, sample_rate):
    """int16 数组 → 16k 单声道 WAV。"""
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(data_int16.tobytes())

# -*- coding: utf-8 -*-
"""语音设置对话框（「文件 → 设置」弹出，复用 SettingsForm，内容与主界面一致）。"""
from PySide6.QtCore import QTimer, QByteArray
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QApplication,
)

from ..config import Config
from ..i18n import tr
from ..version import APP_VERSION
from .settings_form import SettingsForm


class VoiceSettingsDialog(QDialog):
    def __init__(self, cfg: Config, engine, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.engine = engine
        self.setWindowTitle(f"{tr('VT·语音输入法')}  {APP_VERSION}")
        self.setMinimumSize(460, 520)
        self._restore_geometry()
        self._build_ui()

    def _build_ui(self):
        """按当前语言构建界面（语言切换后由 _on_language_changed 调用重建）。"""
        self.setWindowTitle(f"{tr('VT·语音输入法')}  {APP_VERSION}")
        old = getattr(self, "_root", None)
        if old is not None:
            old.setParent(None)
            old.deleteLater()
        self._root = QWidget(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._root)
        lay = QVBoxLayout(self._root)
        lay.setSpacing(8)

        self.form = SettingsForm(self.cfg, self.engine)
        self.form.language_changed.connect(self._on_language_changed)
        lay.addWidget(self.form, 1)

        # 最后一排按钮，右对齐：取消 | 退出 | 隐藏界面（设置改动即自动保存，无保存按钮）
        btn_row = QHBoxLayout()
        cancel_btn = QPushButton(tr("取消"))
        cancel_btn.clicked.connect(self.reject)
        exit_btn = QPushButton(tr("退出"))
        exit_btn.setMinimumHeight(34)
        exit_btn.clicked.connect(self._exit_app)
        hide_btn = QPushButton(tr("隐藏界面"))
        hide_btn.setMinimumHeight(34)
        hide_btn.clicked.connect(self._hide_interface)
        btn_row.addStretch(1)          # 弹性在前 → 整排按钮右对齐
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(exit_btn)
        btn_row.addWidget(hide_btn)
        lay.addLayout(btn_row)

    def _on_language_changed(self):
        """界面语言已切换：延迟重建本对话框（不销毁窗口本身，保持 exec 模态循环）。"""
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._build_ui)

    def _exit_app(self):
        """真实退出程序：先关掉本对话框，再退出应用（含强制兜底，见 MainWindow._exit_app）。"""
        self._save_geometry()
        self.accept()
        print("[exit] 用户请求退出程序（设置对话框）", flush=True)
        import os

        def _force_exit():
            print("[exit] 事件循环未在 2 秒内退出，强制终止进程", flush=True)
            try:
                os._exit(0)
            except Exception:
                pass

        QTimer.singleShot(2000, _force_exit)

        # 同 MainWindow._exit_app：先关掉其他顶层对话框，避免模态框推迟 aboutToQuit
        # （不关的话 cleanup 不执行、事件循环退不出，只能靠 2 秒兜底硬杀）
        app = QApplication.instance()
        for _w in app.topLevelWidgets():
            if _w is not self and isinstance(_w, QDialog):
                try:
                    _w.close()
                except Exception:
                    pass
        QTimer.singleShot(0, app.quit)

    def _hide_interface(self):
        """相当于点击窗口 X：隐藏本界面，程序常驻不退出。"""
        self._save_geometry()
        self.reject()

    # ---- 窗口几何记忆（大小/位置，存 config.dlg_geometry）----
    def _restore_geometry(self):
        """打开时恢复上次的对话框大小与位置。"""
        g = (self.cfg.dlg_geometry or "").strip()
        if not g:
            return
        try:
            self.restoreGeometry(QByteArray.fromBase64(g.encode("ascii")))
        except Exception:
            pass

    def _save_geometry(self):
        """关闭前保存对话框大小与位置（base64 存 config）。"""
        try:
            self.cfg.dlg_geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self.cfg.save()
        except Exception:
            pass

    def closeEvent(self, event):
        """点 X 关闭：保存几何，然后走正常关闭。"""
        self._save_geometry()
        super().closeEvent(event)

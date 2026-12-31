# -*- coding: utf-8 -*-
"""启动提示：双击快捷方式后立即显示「vt输入法启动中...」。

背景（2026-12-29 用户反馈）：双击快捷方式 → 模型加载约 10s → 麦克风浮窗才出现，
期间无任何界面反馈，用户疑虑"是不是没双击"。本组件在 engine.start()（加载模型）
之前显示置顶小窗，浮窗就绪后 dismiss() 关闭，消除疑虑。

实现要点：
  - 无边框 + 置顶 + 不抢焦点（WA_ShowWithoutActivating），不打断用户当前输入。
  - Qt.Tool 窗口不出现在任务栏。
  - show_tip() 里强制 app.processEvents() 绘制一次：随后 engine.start() 在主线程
    阻塞约 10s，提示窗已映射即可保持可见（期间不响应重绘，但文字已显示）。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..i18n import tr


class StartupTip(QWidget):
    def __init__(self):
        super().__init__(None,
                         Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("")   # Qt.Tool 无标题 → 不出现在任务栏

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 10, 18, 10)
        self.lab = QLabel(tr("vt输入法启动中..."))
        self.lab.setStyleSheet(
            "color:#ffffff;background:rgba(30,30,30,225);border-radius:10px;"
            "padding:10px 20px;font-size:15px;")
        lay.addWidget(self.lab)
        self.adjustSize()

    def show_tip(self, app=None):
        """显示并强制绘制一次（随后主线程将被 engine.start() 阻塞）。"""
        scr = None
        try:
            scr = self.screen()
        except Exception:
            scr = None
        if scr is None and app is not None:
            try:
                scr = app.primaryScreen()
            except Exception:
                scr = None
        if scr is not None:
            g = scr.availableGeometry()
            self.move(g.center().x() - self.width() // 2, g.top() + 40)
        self.show()
        self.raise_()
        if app is not None:
            app.processEvents()   # 强制绘制，保证阻塞前已显示

    def dismiss(self):
        """浮窗就绪：关闭启动提示。"""
        try:
            self.close()
        except Exception:
            pass

# -*- coding: utf-8 -*-
"""浮窗：屏幕中下部显示喇叭/麦克风图标 + 输入秒数 + 实时字幕。

参考 VocoType / iSay overlay：无边框、置顶、半透明、鼠标穿透。
"""
from PySide6.QtCore import Qt, QTimer, QRect, Signal
from PySide6.QtGui import QPainter, QColor, QFont, QIcon, QPixmap, QPen
from PySide6.QtWidgets import QWidget, QApplication, QMenu

from .config import Config
from .i18n import tr


class OverlayWindow(QWidget):
    """听写状态浮窗。常驻显示（空闲态话筒 + 听写中秒数）；双击话筒打开主界面。"""

    open_main = Signal()       # 双击话筒 → 打开主窗口
    toggle_request = Signal()  # 双击话筒 / 快捷键触发听写切换
    quit_request = Signal()    # 右键菜单「退出」→ 请求终止程序（2026-11-24 起）
    restart_request = Signal()  # 右键菜单「重启」→ 退出并拉起新实例（2026-12-22 起）
    pause_toggled = Signal(bool)  # 右键菜单「暂停/启用」合并项：True=暂停，False=开始

    def __init__(self, cfg: Config):
        super().__init__()
        self.cfg = cfg
        self._seconds = 0
        self._partial = ""
        self._active = False
        self._paused = False      # 暂停标志（右键菜单「暂停/开始」）
        self._drag_pos = None     # 拖动起点（global - frame topleft）
        self._dragged = False     # 是否已手动拖动（拖动后不再自动定位）
        self._wave_phase = 0.0    # 声波动画相位
        self._timer = QTimer(self)
        self._timer.setInterval(60)   # 声波动画帧率
        self._timer.timeout.connect(self._tick)

        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("vt")

        # 右键菜单：无边框窗口用 CustomContextMenu 才可靠触发
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)

        # 默认大小（30×24：更窄更高，声波完整可见）
        self.setFixedSize(30, 24)

        # 空闲态图标：桌面麦克风剪影 mic_cut.png（纯黑+白/金描边，透明背景，任何桌面清晰）；
        # 回退 rbt_black_border.ico；再回退 🎤 emoji
        self._idle_pix = None
        self._idle_ratio = 1.0
        try:
            import os
            _here = os.path.dirname(os.path.abspath(__file__))
            for _name in ("mic_cut.png", "rbt_black_border.ico"):
                _p = os.path.join(_here, "assets", _name)
                if os.path.isfile(_p):
                    _pix = QPixmap(_p)
                    if not _pix.isNull():
                        self._idle_pix = _pix
                        self._idle_ratio = _pix.width() / _pix.height()
                        break
        except Exception:
            self._idle_pix = None

    def _tick(self):
        if self._active:
            self._wave_phase += 0.4
            self.update()

    def show_idle(self):
        """常驻显示（空闲态）：兔头图标，秒数清零，不计时。"""
        self._active = False
        self._seconds = 0
        self._partial = ""
        self._position()
        self.show()
        self.raise_()
        self._timer.stop()
        self.update()

    def show_active(self):
        """显示浮窗并开始计时（听写中，声波图标）。"""
        self._active = True
        self._seconds = 0
        self._partial = ""
        self._position()
        self.show()
        self.raise_()
        self._timer.start()
        self.update()

    def mouseDoubleClickEvent(self, event):
        """双击话筒 → 打开主界面。"""
        if event.button() == Qt.LeftButton:
            self.open_main.emit()
        super().mouseDoubleClickEvent(event)

    def _show_menu(self, pos):
        """右键菜单：「暂停/启用」（合并为一条）+「设置」+「退出」。

        第一条按当前状态显示「暂停」或「启用」，点击即切换；
        其余项保持不变。
        """
        menu = QMenu(self)
        # 合并：暂停 / 启用 二合一，按当前 _paused 状态切换
        label = tr("启用") if self._paused else tr("暂停")
        act_toggle = menu.addAction(label)
        act_toggle.triggered.connect(lambda: self._set_paused(not self._paused))
        act_set = menu.addAction(tr("设置"))     # 设置 = 打开主界面（设置窗口）
        act_set.triggered.connect(self.open_main.emit)
        menu.addSeparator()
        act_restart = menu.addAction(tr("重启"))        # 2026-12-22 新增
        act_restart.triggered.connect(self.restart_request.emit)
        act_quit = menu.addAction(tr("退出"))
        # 走 quit_request 信号 → main.py 接到 MainWindow._exit_app（关模态框 + 2 秒兜底 +
        # os._exit）。原先直连 QApplication.instance().quit()，在存在窗口模态对话框时
        # Qt 会推迟 aboutToQuit，导致 cleanup 不执行、进程退不掉（2026-11-24 实测）。
        act_quit.triggered.connect(self.quit_request.emit)
        menu.exec(self.mapToGlobal(pos))

    def _set_paused(self, paused):
        """右键菜单「暂停/启用」：先同步显示，再回发信号让引擎切换。"""
        self.sync_paused(paused)
        self.pause_toggled.emit(self._paused)

    def sync_paused(self, paused):
        """只同步暂停显示（不回发信号）。

        供引擎侧自动解除暂停时调用（如暂停中按快捷键立即恢复），
        否则浮窗会残留红色斜杠、右键菜单仍显示「启用」。
        """
        self._paused = bool(paused)
        self.setToolTip(tr("VT·语音输入法 · 已暂停（右键「暂停/启用」切换）") if self._paused
                        else tr("VT·语音输入法 · 听写中可用"))
        print(f"[overlay] {'暂停（暂停运行，程序常驻）' if self._paused else '启用（恢复听写）'}")
        self.update()   # 立即重绘，图标加/去红色斜杠

    def mousePressEvent(self, event):
        """左键按下：记录拖动起点。"""
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        """左键按住移动：拖动窗口。"""
        if (event.buttons() & Qt.LeftButton) and self._drag_pos is not None:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            self._dragged = True   # 拖动后保持自定义位置
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def set_partial(self, text: str):
        """实时字幕：浮窗不再显示识别文字（仅存文本，声波图标保持）。"""
        self._partial = text

    def hide_idle(self):
        """隐藏浮窗并停止计时。"""
        self._active = False
        self._timer.stop()
        self.hide()

    def _position(self):
        """放到屏幕水平居中、靠近任务栏（工作区底边留 12px）。

        若用户已手动拖动过（_dragged），则保持当前位置不重置。
        """
        if self._dragged:
            return
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 12
        self.move(x, y)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # 背景全透明（不绘制胶囊底）——悬浮窗口不遮挡下方内容

        if self._active:
            # 语音输入中：声波图标（5 根音波条，动态起伏）。
            # 深蓝填充 + 白色描边：浅色/深色桌面都清晰可见（与话筒剪影的对比策略一致）。
            import math
            n = 5
            cx = self.width() / 2
            spacing = 5.5
            base, amp = 4.0, 6.0
            p.setBrush(QColor(0, 122, 255))        # 深蓝
            p.setPen(QColor(255, 255, 255, 235))   # 白描边
            for i in range(n):
                x = cx - (n - 1) * spacing / 2 + i * spacing
                h = base + amp * (0.5 + 0.5 * math.sin(self._wave_phase + i * 0.9))
                y = self.height() / 2 - h / 2
                p.drawRoundedRect(int(x - 1.5), int(y), 3, int(h), 1.5, 1.5)
        else:
            # 空闲：麦克风剪影；暂停时叠加红色斜杠（视觉区分）
            if self._idle_pix is not None:
                ph = 20
                pw = min(int(ph * self._idle_ratio), 26)
                pm = self._idle_pix.scaled(pw, ph,
                                           Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation)
                x = (self.width() - pm.width()) // 2
                y = (self.height() - pm.height()) // 2
                p.drawPixmap(x, y, pm)
                if self._paused:
                    # 红色斜杠（左上→右下）：醒目表示已暂停
                    p.setPen(QColor(220, 38, 38, 235))   # 红色
                    p.setRenderHint(QPainter.Antialiasing)
                    p.setPen(QPen(QColor(220, 38, 38, 235), 2.0,
                                   Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(int(self.width() * 0.15), int(self.height() * 0.15),
                                int(self.width() * 0.85), int(self.height() * 0.85))
                    # 白色描边提升对比
                    p.setPen(QPen(QColor(255, 255, 255, 180), 3.5,
                                   Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(int(self.width() * 0.15), int(self.height() * 0.15),
                                int(self.width() * 0.85), int(self.height() * 0.85))
                    p.setPen(QPen(QColor(220, 38, 38, 235), 2.0,
                                   Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(int(self.width() * 0.15), int(self.height() * 0.15),
                                int(self.width() * 0.85), int(self.height() * 0.85))
            else:
                # 回退：话筒图标（带细阴影，浅/深背景都可见）
                p.setFont(QFont("Segoe UI Emoji", 9))
                p.setPen(QColor(30, 30, 40, 160))
                p.drawText(self.rect().translated(1, 1), Qt.AlignCenter, "🎤")
                p.setPen(Qt.white)
                p.drawText(self.rect(), Qt.AlignCenter, "🎤")
                if self._paused:
                    p.setPen(QPen(QColor(220, 38, 38, 235), 2.0,
                                   Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(int(self.width() * 0.15), int(self.height() * 0.15),
                                int(self.width() * 0.85), int(self.height() * 0.85))
        p.end()


class SubtitleWindow(QWidget):
    """字幕浮窗：透明背景、鼠标穿透、兔头图标同一行、水平居中显示识别文字。

    勾选「字幕」后常驻显示；听写中 partial_text → set_text 实时更新。
    位置跟随兔头浮窗（overlay）当前几何：字幕在其所在行（2026-12-03 由
    "上方一行"改为同行——听写中兔头隐藏，字幕应顶替其原位置）。
    """

    def __init__(self, cfg, overlay):
        super().__init__()
        self.cfg = cfg
        self.overlay = overlay
        self._text = ""
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)   # 鼠标穿透，不挡操作
        self.setFixedHeight(self.cfg.subtitle_size + 16)
        self.hide()

    def set_text(self, text):
        """实时字幕：更新文字并重定位（勾选字幕才显示）。"""
        self._text = text
        self.setFixedHeight(self.cfg.subtitle_size + 16)   # 字号变化时适配高度
        print(f"[subtitle] set_text en={self.cfg.subtitle_enabled} "
              f"win_shown={self.isVisible()} len={len(text)} {text[:30]!r}")
        if not self.cfg.subtitle_enabled:
            return
        self._relayout()
        self.update()

    def _relayout(self):
        """自适应宽度 + 定位到兔头浮窗所在行、水平居中。

        2026-12-03 用户反馈：字幕原显示在兔头上方一行，但听写中兔头浮窗
        被隐藏，字幕"飘在上面一行"下方空着。改为与兔头同一行（听写中
        字幕顶替兔头原位置；空闲时字幕为空透明，与兔头重叠无碍）。
        """
        f = QFont(self.cfg.subtitle_font, self.cfg.subtitle_size)
        f.setBold(self.cfg.subtitle_bold)
        # 用配置字体测宽
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(f)
        w = int(fm.horizontalAdvance(self._text)) + 28
        w = max(60, min(w, 600))
        self.setFixedWidth(w)
        # 不再要求 overlay 可见：字幕启用时听写中会隐藏声波浮窗（避免叠加），
        # 但其 geometry 仍有效，字幕继续定位在其原位置一行（2026-12-02）。
        if self.overlay is not None:
            g = self.overlay.geometry()
            x = g.center().x() - self.width() // 2
            y = g.top() + (g.height() - self.height()) // 2   # 兔头同一行
            self.move(x, y)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self._text:
            # 空文字必须用 Clear 模式擦除上一帧：直接 return 会把旧文字像素
            # 留在分层窗口缓冲里（听写结束后字幕永久残留，2026-12-02 截图实测）。
            # SourceOver 画全透明是 no-op，清不掉，必须 CompositionMode_Clear。
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(self.rect(), Qt.transparent)
            p.end()
            return
        f = QFont(self.cfg.subtitle_font, self.cfg.subtitle_size)
        f.setBold(self.cfg.subtitle_bold)
        p.setFont(f)
        # 文字色（用户可选）+ 黑色细描边（深/浅背景都可见）
        p.setPen(QColor(0, 0, 0, 220))
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            p.drawText(self.rect().translated(dx, dy), Qt.AlignCenter, self._text)
        p.setPen(QColor(self.cfg.subtitle_color))
        p.drawText(self.rect(), Qt.AlignCenter, self._text)
        p.end()

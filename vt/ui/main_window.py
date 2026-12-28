# -*- coding: utf-8 -*-
"""主窗口：设置页（第一排三复选框：语音播报/本机mic/手机，后两者互斥）。

主界面直接承载设置（复用 SettingsForm）；「文件 → 设置」弹出同内容对话框，
「文件 → 手机连接」显示二维码。浮窗为主入口（双击打开本窗口）。
关闭 = 隐藏回浮窗（程序常驻）；退出走菜单「文件 → 退出」。
"""
from PySide6.QtCore import Qt, QByteArray
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QApplication, QMessageBox, QDialog,
)

from .. import paths, qr, server
from ..config import Config
from ..version import APP_VERSION
from .settings_form import SettingsForm


class MainWindow(QMainWindow):
    def __init__(self, cfg: Config, engine):
        super().__init__()
        self.cfg = cfg
        self.engine = engine
        self.setWindowTitle(tr("VT·语音输入法") + "  " + APP_VERSION)
        self.setMinimumSize(460, 520)
        self._build_ui()
        self._build_menu()
        self._restore_geometry()

    # ---- 设置页（第一排三复选框 + 模型 + 快捷键与唤醒）----
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)
        lay.setSpacing(8)

        # 可复用设置表单
        self.form = SettingsForm(self.cfg, self.engine)
        lay.addWidget(self.form, 1)

        # 最后一排按钮，两端对齐：手机端安装 | 退出 | 隐藏界面(右)
        # 设置项改动即自动保存，不再需要点保存按钮（2026-11-23 起）
        # 「强制更新」2026-12-05 从本排删除，移至「文件」菜单（用户要求）。
        btn_row = QHBoxLayout()
        exit_btn = QPushButton(tr("退出"))
        exit_btn.setMinimumHeight(36)
        exit_btn.clicked.connect(self._exit_app)
        hide_btn = QPushButton(tr("隐藏界面"))
        hide_btn.setMinimumHeight(36)
        hide_btn.clicked.connect(self._hide_interface)
        phone_btn = QPushButton(tr("手机端安装"))
        phone_btn.setMinimumHeight(36)
        phone_btn.clicked.connect(self._show_phone_install)
        btn_row.addStretch(1)                      # 中间弹性 → 两端对齐，并与其他按钮分开
        btn_row.addWidget(phone_btn)
        btn_row.addWidget(exit_btn)
        btn_row.addWidget(hide_btn)
        lay.addLayout(btn_row)

    def _on_force_update(self):
        """「强制更新」（文件菜单项）：强制检查→下载→安装→自动重启到最新版
        （忽略暂不升级记忆）。状态反馈显示在菜单项文本/禁用上（2026-12-05 移入菜单）。"""
        from ..updater import Updater
        if not hasattr(self, "_force_updater") or self._force_updater is None:
            self._force_updater = Updater(cfg=self.cfg)
            self._force_updater.force_result.connect(self._on_force_result)
            def _on_force_state(s):
                # 升级/下载失败时恢复菜单项，允许重试（成功则程序随即退出，无需恢复）
                if "失败" in s:
                    self.force_action.setEnabled(True)
                    self.force_action.setText(tr("强制更新"))
                else:
                    self.force_action.setText(s if len(s) < 12 else s[:9] + "…")
            self._force_updater.state_changed.connect(_on_force_state)
            self._force_updater.progress.connect(
                lambda p: self.force_action.setText(tr("下载中…%d%%") % p))
        self.force_action.setEnabled(False)
        self.force_action.setText(tr("检查更新中…"))
        self._force_updater.force_update()

    def _on_force_result(self, is_new, latest, current):
        """强制更新结果：开始重装→后台下载安装（程序将退出重启）；失败→恢复菜单项。"""
        if is_new:
            v = latest or current
            self.force_action.setText(tr("正在重装 v%s…") % v if v else "正在重装…")
            return
        self.force_action.setEnabled(True)
        self.force_action.setText(tr("强制更新"))
        QMessageBox.information(self, "强制更新失败",
                                "未能获取版本信息，未执行重装。请检查网络后重试。")

    def _exit_app(self):
        """真实退出程序（点「退出」按钮，与「隐藏界面」是两回事）。

        2026-11-24 修「点退出程序没终止」：
        1) 保存窗口几何 → 2) Qt 退出事件循环（触发 aboutToQuit 的 cleanup）
        3) 兜底：2 秒后进程仍存活则 os._exit(0) 强制结束。
        cleanup 里的 join 最长约 3 秒，故兜底放 2 秒之后不会打断正常清理。
        """
        self._save_geometry()
        print("[exit] 用户请求退出程序", flush=True)
        import os
        from PySide6.QtCore import QTimer

        def _force_exit():
            print("[exit] 事件循环未在 2 秒内退出，强制终止进程", flush=True)
            try:
                os._exit(0)
            except Exception:
                pass

        QTimer.singleShot(2000, _force_exit)

        # 先关掉除本窗口外的所有顶层窗口（含模态对话框，如「自动升级」进度框）。
        # 2026-11-24 实测：存在未关闭的模态对话框时 Qt 会推迟 aboutToQuit，
        # 导致 cleanup 不执行、事件循环退不出（日志里只见 [exit] 用户请求退出，
        # 没有 cleanup 链），只能靠上面的 2 秒兜底硬杀。
        app = QApplication.instance()
        for _w in app.topLevelWidgets():
            if _w is not self and isinstance(_w, QDialog):
                try:
                    _w.close()
                except Exception:
                    pass
        app.quit()

    def _restart_app(self):
        """浮窗右键菜单「重启」：退出当前进程，约 3 秒后拉起新实例。

        单实例锁（QLockFile）随进程退出自动释放；新实例延迟 3 秒启动，
        此时锁已释放可正常拿锁（若旧进程清理慢，tryLock(2000) 仍会等待）。
        """
        import subprocess, sys
        print("[exit] 用户请求重启程序", flush=True)
        cmd = subprocess.list2cmdline([sys.executable] + sys.argv[1:])
        try:
            subprocess.Popen(
                ["cmd.exe", "/c", f"timeout /t 3 /nobreak >nul & {cmd}"],
                creationflags=0x08000000,  # CREATE_NO_WINDOW：不弹黑窗
            )
        except Exception as e:
            print(f"[exit] 重启拉起新实例失败: {e}", flush=True)
        self._exit_app()

    def open_window(self):
        """打开/展开主窗口（浮窗双击话筒、右键「设置」、快捷键触发）。

        2026-12-04 修「主窗口已打开时停在任务栏不展开」：原处理只
        show()+raise_()+activateWindow()，窗口**最小化到任务栏**时 show() 不会
        还原成正常状态（Qt 保持最小化），表现为双击没反应。三种情况统一：
        - 已最小化 → showNormal() 还原；
        - 已隐藏（点 X / 隐藏界面）→ show()；
        - 已打开且未最小化 → 仅置顶抢焦点。
        """
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()

    def _hide_interface(self):
        """相当于点击窗口 X：隐藏回浮窗，程序常驻不退出。"""
        self._save_geometry()
        self.hide()

    # ---- 窗口几何记忆（大小/位置，存 config.win_geometry）----
    def _restore_geometry(self):
        """启动/重开时恢复上次的窗口大小与位置。"""
        g = (self.cfg.win_geometry or "").strip()
        if not g:
            return
        try:
            self.restoreGeometry(QByteArray.fromBase64(g.encode("ascii")))
        except Exception:
            pass

    def _save_geometry(self):
        """隐藏/退出前保存窗口大小与位置（base64 存 config）。"""
        try:
            self.cfg.win_geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self.cfg.save()
        except Exception:
            pass

    def hideEvent(self, event):
        """任何隐藏（点 X / 隐藏界面按钮）都记忆几何。"""
        self._save_geometry()
        super().hideEvent(event)

    # ---- 菜单栏：文件(手机连接/设置/退出) + 帮助(关于) ----
    def _build_menu(self):
        menubar = self.menuBar()

        file_menu = menubar.addMenu(tr("文件"))
        a_conn = QAction(tr("手机扫码安装"), self)
        a_conn.triggered.connect(self._show_phone_install)
        file_menu.addAction(a_conn)
        a_link = QAction(tr("手机连接"), self)
        a_link.triggered.connect(self._show_phone_connect)
        file_menu.addAction(a_link)
        # ESP32 无线麦连接设置（2026-12-17 任务书：从主界面第一行移入菜单，弹设置窗口）
        a_esp32 = QAction(tr("ESP32连接设置"), self)
        a_esp32.triggered.connect(self._show_esp32_settings)
        file_menu.addAction(a_esp32)
        a_vp = QAction(tr("声纹注册"), self)
        a_vp.triggered.connect(self._show_voiceprint)
        file_menu.addAction(a_vp)
        a_sub = QAction(tr("字幕设置"), self)
        a_sub.triggered.connect(self._show_subtitle_settings)
        file_menu.addAction(a_sub)
        a_wl = QAction(tr("同音字白名单"), self)
        a_wl.triggered.connect(self._show_whitelist)
        file_menu.addAction(a_wl)
        a_autochk = QAction(tr("开机检查新版本"), self)
        a_autochk.setCheckable(True)
        a_autochk.setChecked(bool(getattr(self.cfg, "auto_check_update", True)))
        a_autochk.triggered.connect(self._toggle_auto_check_update)
        file_menu.addAction(a_autochk)
        file_menu.addSeparator()
        # 强制更新（2026-12-05 从按钮行移到「文件」菜单）：强制检查→下载→安装→
        # 自动重启到最新版，忽略暂不升级记忆。状态反馈直接改菜单项文本/禁用。
        self.force_action = QAction(tr("强制更新"), self)
        self.force_action.triggered.connect(self._on_force_update)
        file_menu.addAction(self.force_action)
        file_menu.addSeparator()
        a_exit = QAction(tr("退出"), self)
        a_exit.triggered.connect(self._exit_app)   # 与「退出」按钮同一入口（含强制兜底）
        file_menu.addAction(a_exit)

        help_menu = menubar.addMenu(tr("帮助"))
        a_manual = QAction(tr("使用手册"), self)
        a_manual.triggered.connect(self._show_manual)
        help_menu.addAction(a_manual)
        a_about = QAction(tr("关于"), self)
        a_about.triggered.connect(self._show_about)
        help_menu.addAction(a_about)

    # ---- 开机检查新版本（文件菜单 → 开关）：保存到配置，下次启动生效 ----
    def _toggle_auto_check_update(self, checked):
        try:
            self.cfg.auto_check_update = bool(checked)
            self.cfg.save()
        except Exception:
            pass

    # ---- 使用手册（帮助菜单 → 富文本手册窗口：目录 + 正文）----
    def _show_manual(self):
        from .user_manual import UserManualDialog
        dlg = UserManualDialog(self.cfg, self)
        dlg.exec()

    # ---- 声纹注册（文件菜单 → 弹出注册窗口，电脑端）----
    def _show_voiceprint(self):
        # 已注册过 → 确认后才重新注册并覆盖旧声纹（2026-11-21）
        try:
            from .. import speaker as spk
            if spk.SpeakerVerifier.get().is_registered():
                ret = QMessageBox.question(
                    self, "声纹注册",
                    "您已注册过声纹。\n是否重新注册并覆盖旧的声纹？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ret != QMessageBox.Yes:
                    return   # 用户取消 → 不重新注册
        except Exception:
            pass   # 已注册判断失败 → 直接打开（不阻断）
        from .voiceprint_dialog import VoicePrintDialog
        dlg = VoicePrintDialog(self.cfg, self)
        dlg.exec()

    # ---- 字幕设置（文件菜单 → 弹出字体/字号/颜色设置）----
    def _show_subtitle_settings(self):
        from .subtitle_settings_dialog import SubtitleSettingsDialog
        dlg = SubtitleSettingsDialog(self.cfg, self.engine, self)
        dlg.exec()

    def _show_whitelist(self):
        """同音字白名单（文件菜单 → 管理窗口：加入/删除/导入/导出）。"""
        try:
            from .whitelist_dialog import WhitelistDialog
            dlg = WhitelistDialog(self.cfg, self)
            dlg.exec()
        except Exception as e:
            QMessageBox.warning(self, "同音字白名单", f"打开失败：{e}")

    def _show_about(self):
        QMessageBox.about(
            self, "关于 VT·语音输入法",
            "VT·语音输入法（Voice Type）\n\n"
            "手机/本机麦克风 → 语音识别 → 自动注入文字\n"
            "模型：语音识别 大/小（可选）+ 语义指令 + 标点恢复\n"
            "浮窗为主入口：双击话筒打开本窗口")

    # ---- 手机扫码安装（文件菜单/按钮 → 弹窗：二维码指向手机端安装页，扫码打开下载界面）----
    def _show_phone_install(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("手机端安装")
        dlg.setMinimumWidth(380)
        lay = QVBoxLayout(dlg)

        top = QHBoxLayout()
        qr_label = QLabel("二维码")
        qr_label.setFixedSize(150, 150)
        qr_label.setAlignment(Qt.AlignCenter)
        qr_label.setStyleSheet("border:1px solid #ccc;")
        top.addWidget(qr_label, 0)

        info = QVBoxLayout()
        ip = server.get_lan_ip()
        http_port = getattr(self.cfg, "http_port", 8091)
        # 2026-12-17：二维码不再编码 APK 二进制直链（手机扫码器常只下载不弹安装），
        # 改编码 /phone-install HTML 页：扫码打开下载界面 → 点按钮下载 → 按指引安装。
        apk_url = f"http://{ip}:{http_port}/vt-phone.apk"
        install_url = f"http://{ip}:{http_port}/phone-install"
        ws_url = f"ws://{ip}:{self.cfg.ws_port}"
        url_label = QLabel(f"手机端下载页：{install_url}\n手机端 APK 直链：{apk_url}\n电脑连接地址：{ws_url}")
        url_label.setWordWrap(True)
        tip = QLabel("手机连同一局域网 → 扫二维码打开下载页 → 点「下载手机端APK」→\n"
                     "从通知栏/文件管理器打开 vt-phone.apk 安装（首次允许未知应用）\n"
                     "装好后 App 内「扫码连接」自动填地址")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#888;")
        info.addWidget(url_label)
        info.addWidget(tip)
        info.addStretch(1)
        top.addLayout(info, 1)
        lay.addLayout(top)

        btn_row = QHBoxLayout()
        copy_btn = QPushButton(tr("复制下载地址"))
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(install_url))
        close_btn = QPushButton(tr("关闭"))
        close_btn.clicked.connect(dlg.accept)
        btn_row.addStretch(1)
        btn_row.addWidget(copy_btn)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        try:
            pix = qr.make_qr_pixmap(install_url)
            # 标签必须 ≥ 二维码自然尺寸：原固定 150px 会把码
            # 裁掉一圈 → 手机完全扫不出（2026-12-17 实测解码失败）。随码定尺，
            # 1:1 像素不缩放最清晰。
            qr_label.setFixedSize(pix.width() + 8, pix.height() + 8)
            qr_label.setPixmap(pix)
        except Exception:
            qr_label.setText(tr("二维码失败"))

        dlg.exec()

    # ---- 手机连接（文件菜单 → 弹出窗口显示二维码 + 提示）----
    def _show_phone_connect(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("手机连接")
        dlg.setMinimumWidth(360)
        lay = QVBoxLayout(dlg)

        top = QHBoxLayout()
        qr_label = QLabel("二维码")
        qr_label.setFixedSize(140, 140)
        qr_label.setAlignment(Qt.AlignCenter)
        qr_label.setStyleSheet("border:1px solid #ccc;")
        top.addWidget(qr_label, 0)

        info = QVBoxLayout()
        ip = server.get_lan_ip()
        http_port = getattr(self.cfg, "http_port", 8091)
        payload = f"http://{ip}:{http_port}"
        ws_url = f"ws://{ip}:{self.cfg.ws_port}"
        ws_label = QLabel(f"电脑地址：{ws_url}\n电脑端下载页：{payload}")
        ws_label.setWordWrap(True)
        tip = QLabel("本页只提供电脑端安装包下载。\n手机端 APK 请用「文件 → 手机扫码安装」：\n那里二维码直接指向 APK，局域网内扫码即装。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#888;")
        info.addWidget(ws_label)
        info.addWidget(tip)
        info.addStretch(1)
        top.addLayout(info, 1)
        lay.addLayout(top)

        close_btn = QPushButton(tr("关闭"))
        close_btn.clicked.connect(dlg.accept)
        lay.addWidget(close_btn, 0, Qt.AlignRight)

        try:
            pix = qr.make_qr_pixmap(payload)
            # 同「手机扫码安装」：标签随码定尺，固定 140px 会裁剪二维码
            # 导致手机扫描无效（2026-12-17 实测解码失败）
            qr_label.setFixedSize(pix.width() + 8, pix.height() + 8)
            qr_label.setPixmap(pix)
        except Exception:
            qr_label.setText(tr("二维码失败"))

        dlg.exec()

    # ---- ESP32 连接设置（文件菜单 → 弹出设置窗口：连接方式 + 噪音检测）----
    def _show_esp32_settings(self):
        from .esp32_settings_dialog import Esp32SettingsDialog
        print("[esp32ui] 打开 ESP32 连接设置窗口（文件菜单）", flush=True)
        dlg = Esp32SettingsDialog(self.cfg, self.engine, self)
        dlg.exec()

    def closeEvent(self, event):
        # 关闭主窗口 → 隐藏回浮窗（程序常驻，不退出）；退出走菜单「文件→退出」
        event.ignore()
        self.hide()

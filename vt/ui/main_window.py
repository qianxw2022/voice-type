# -*- coding: utf-8 -*-
"""主窗口：设置页（第一排三复选框：语音播报/本机mic/手机，后两者互斥）。

主界面直接承载设置（复用 SettingsForm）；「文件 → 设置」弹出同内容对话框，
「文件 → 手机连接」显示二维码。浮窗为主入口（双击打开本窗口）。
关闭 = 隐藏回浮窗（程序常驻）；退出走菜单「文件 → 退出」。
"""
from PySide6.QtCore import Qt, QByteArray, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QApplication, QMessageBox, QDialog,
)

from .. import paths, qr, server
from .. import i18n
from ..config import Config
from ..http_server import PHONE_APK_OSS_URL
from ..version import APP_VERSION
from ..i18n import tr
from .settings_form import SettingsForm


class MainWindow(QMainWindow):
    # 2027-01-01：手机连上（WS 线程）→ 排队到 UI 线程 → 自动勾选「手机」复选框
    sig_phone_connected = Signal()

    def __init__(self, cfg: Config, engine):
        super().__init__()
        self.cfg = cfg
        self.engine = engine
        self.setWindowTitle(tr("VT·语音输入法") + "  " + APP_VERSION)
        self.setMinimumSize(460, 520)
        self._build_ui()
        self._build_menu()
        self._restore_geometry()
        self.sig_phone_connected.connect(self._on_phone_paired)

    # ---- 设置页（第一排三复选框 + 模型 + 快捷键与唤醒）----
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        lay = QVBoxLayout(central)
        lay.setSpacing(8)

        # 可复用设置表单
        self.form = SettingsForm(self.cfg, self.engine)
        # 勾选「英文界面」切换语言 → 立即重建界面（菜单/标题/表单），无需重启程序
        self.form.language_changed.connect(self._on_language_changed)
        lay.addWidget(self.form, 1)

        # 最后一排按钮，两端对齐：退出 | 隐藏界面(右)
        # 设置项改动即自动保存，不再需要点保存按钮（2026-11-23 起）
        # 「强制更新」2026-12-05 从本排删除，移至「文件」菜单（用户要求）。
        # 「手机端安装」2027-01-01 从本排删除，移至「文件」菜单（已有「手机扫码安装」，重复）。
        btn_row = QHBoxLayout()
        exit_btn = QPushButton(tr("退出"))
        exit_btn.setMinimumHeight(36)
        exit_btn.clicked.connect(self._exit_app)
        hide_btn = QPushButton(tr("隐藏界面"))
        hide_btn.setMinimumHeight(36)
        hide_btn.clicked.connect(self._hide_interface)
        btn_row.addStretch(1)                      # 中间弹性 → 两端对齐，并与其他按钮分开
        btn_row.addWidget(exit_btn)
        btn_row.addWidget(hide_btn)
        lay.addLayout(btn_row)

    def _on_language_changed(self):
        """界面语言已切换（SettingsForm.language_changed）：原地重建菜单/标题/表单。

        2027-01-01：用户要求点「英文界面（English UI）」后界面立即刷新，不必重启程序。
        - 先取走旧中央控件，再按新语言重建（_build_ui 内重新连接 language_changed）；
        - 菜单栏清空后重建（_build_menu 里 QAction 文案按新语言求值）；
        - 浮窗提示文本按新语言更新（右键菜单本身每次打开时按 tr() 取新文案）。
        """
        try:
            i18n.apply_config(self.cfg)
            self.setWindowTitle(tr("VT·语音输入法") + "  " + APP_VERSION)
            self.menuBar().clear()
            self._build_menu()
            old = self.takeCentralWidget()
            self._build_ui()
            if old is not None:
                old.deleteLater()
            ov = getattr(self.engine, "overlay", None)
            if ov is not None:
                ov.setToolTip(
                    tr("VT·语音输入法 · 已暂停（右键「暂停/启用」切换）")
                    if getattr(ov, "_paused", False)
                    else tr("VT·语音输入法 · 听写中可用"))
        except Exception as e:
            print(f"[i18n] 界面刷新失败: {e}", flush=True)

    def _on_force_update(self):
        """「强制更新」（文件菜单项）：强制检查→下载→安装→自动重启到最新版
        （忽略暂不升级记忆）。状态反馈显示在菜单项文本/禁用上（2026-12-05 移入菜单）。"""
        from ..updater import Updater
        if not hasattr(self, "_force_updater") or self._force_updater is None:
            self._force_updater = Updater(cfg=self.cfg)
            self._force_updater.force_result.connect(self._on_force_result)
            def _on_force_state(s):
                # 升级/下载失败时恢复菜单项，允许重试（成功则程序随即退出，无需恢复）
                if tr("失败") in s or "失败" in s:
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
            self.force_action.setText(tr("正在重装 v%s…") % v if v else tr("正在重装…"))
            return
        self.force_action.setEnabled(True)
        self.force_action.setText(tr("强制更新"))
        QMessageBox.information(self, tr("强制更新失败"),
                                tr("未能获取版本信息，未执行重装。请检查网络后重试。"))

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

    # ---- 菜单栏：文件(手机扫码配对/设置/退出) + 帮助(关于) ----
    def _build_menu(self):
        menubar = self.menuBar()

        file_menu = menubar.addMenu(tr("文件"))
        a_conn = QAction(tr("手机扫码安装"), self)
        a_conn.triggered.connect(self._show_phone_install)
        file_menu.addAction(a_conn)
        # 2026-12-31 用户要求：菜单项「手机连接」→「手机扫码配对」
        a_link = QAction(tr("手机扫码配对"), self)
        a_link.triggered.connect(self._show_phone_connect)
        file_menu.addAction(a_link)
        a_vp = QAction(tr("声纹注册"), self)
        a_vp.triggered.connect(self._show_voiceprint)
        file_menu.addAction(a_vp)
        a_sub = QAction(tr("字幕设置"), self)
        a_sub.triggered.connect(self._show_subtitle_settings)
        file_menu.addAction(a_sub)
        a_wl = QAction(tr("同音字白名单"), self)
        a_wl.triggered.connect(self._show_whitelist)
        file_menu.addAction(a_wl)
        # 模型下载/管理（2026-12-29）：列出全部模型，勾选未安装的下载，解决「模型缺失只能重装」
        a_models = QAction(tr("模型下载"), self)
        a_models.triggered.connect(self._show_model_manager)
        file_menu.addAction(a_models)
        # 硬件检测（2026-12-31 用户要求）：判断当前硬件适配模型情况并给出建议，
        # 硬件配置较低时建议只开基本模型（仅保留 ASR）。
        a_hw = QAction(tr("硬件检测"), self)
        a_hw.triggered.connect(self._show_hardware_detect)
        file_menu.addAction(a_hw)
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

    # ---- 模型下载/管理（文件菜单 → 列出全部模型，勾选未安装的下载，解决「模型缺失只能重装」）----
    def _show_model_manager(self):
        from .model_download_dialog import ModelManageDialog
        from .. import model_manager
        base_url = model_manager.resolve_base_url(self.cfg)
        manifest = None
        if base_url:
            try:
                manifest = model_manager.fetch_manifest(base_url)
            except Exception:
                manifest = None
        dlg = ModelManageDialog(self.cfg, self, manifest=manifest)
        dlg.exec()

    # ---- 硬件检测（文件菜单 → 判断硬件适配模型并给出建议，低配只开基本模型）----
    def _show_hardware_detect(self):
        from .hardware_detect_dialog import HardwareDetectDialog
        dlg = HardwareDetectDialog(self.cfg, self)
        dlg.exec()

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
                    self, tr("声纹注册"),
                    tr("您已注册过声纹。\n是否重新注册并覆盖旧的声纹？"),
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
            QMessageBox.warning(self, tr("同音字白名单"), tr("打开失败：%s") % e)

    def _show_about(self):
        QMessageBox.about(
            self, tr("关于 VT·语音输入法"),
            tr("VT·语音输入法（Voice Type）\n\n"
               "手机/本机麦克风 → 语音识别 → 自动注入文字\n"
               "模型：语音识别 大/小（可选）+ 语义指令 + 标点恢复\n"
               "浮窗为主入口：双击话筒打开本窗口"))

    # ---- 手机扫码安装（弹窗：二维码直接编码 OSS 直链，扫码即下载 APK，无中间页面）----
    def _show_phone_install(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("手机端安装"))
        dlg.setMinimumWidth(300)
        lay = QVBoxLayout(dlg)

        # 二维码直接编码阿里云 OSS 最新版直链（.bin，响应头 Content-Disposition 已 RFC5987
        # 编码成 .apk）：扫码即直接下载 APK，不经过任何网页；地址固定不依赖电脑局域网 IP。
        # 2026-12-29 参照 SubtitleHear「手机字幕」安装法，去繁就简（用户不关心安装步骤）。
        apk_url = PHONE_APK_OSS_URL

        qr_label = QLabel()
        qr_label.setAlignment(Qt.AlignCenter)
        qr_label.setStyleSheet("border:1px solid #ccc;")
        lay.addWidget(qr_label, 0, Qt.AlignHCenter)

        tip = QLabel(tr("扫码即可下载安装"))
        tip.setAlignment(Qt.AlignCenter)
        tip.setStyleSheet("color:#666;")
        lay.addWidget(tip)

        btn_row = QHBoxLayout()
        copy_btn = QPushButton(tr("复制下载地址"))
        copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(apk_url))
        close_btn = QPushButton(tr("关闭"))
        close_btn.clicked.connect(dlg.accept)
        btn_row.addStretch(1)
        btn_row.addWidget(copy_btn)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        try:
            pix = qr.make_qr_pixmap(apk_url)
            # 标签必须 ≥ 二维码自然尺寸：原固定 150px 会把码裁掉一圈 → 手机完全扫不出。
            # 随码定尺，1:1 像素不缩放最清晰。
            qr_label.setFixedSize(pix.width() + 8, pix.height() + 8)
            qr_label.setPixmap(pix)
        except Exception:
            qr_label.setText(tr("二维码失败"))

        dlg.exec()

    # ---- 手机连接（文件菜单 → 弹出二维码窗口：手机扫一扫自动配对）----
    # 2026-12-31 抽到 phone_connect_dialog.show_phone_connect；二维码编码本机 WS 地址，
    # 手机「手机麦克风」扫码后自动连入并广播音频；手机连上后本窗口自动关闭回主界面。
    def _show_phone_connect(self):
        from .phone_connect_dialog import show_phone_connect
        # 2026-12-31 用户要求：手机扫码配对成功后自动勾选主界面「手机」复选框
        show_phone_connect(self.cfg, self.engine, self, on_paired=self._on_phone_paired)

    def _on_phone_paired(self):
        """手机扫码配对成功回调（UI 线程）：自动勾选「手机」复选框，音源切到手机。

        mobile_chk.setChecked(True) 会经 toggled → save() 写入 input_source="phone"、
        phone_via="phone" 并即时调 engine.set_input_source("phone")；已勾选时无副作用。
        """
        try:
            self.form.mobile_chk.setChecked(True)
        except Exception as e:
            print(f"[phone] 配对后自动勾选「手机」失败: {e}", flush=True)

    def closeEvent(self, event):
        # 关闭主窗口 → 隐藏回浮窗（程序常驻，不退出）；退出走菜单「文件→退出」
        event.ignore()
        self.hide()

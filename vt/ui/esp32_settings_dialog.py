# -*- coding: utf-8 -*-
"""ESP32 连接设置窗口（文件菜单 → ESP32连接设置，模态弹窗）。

承载 ESP32 无线麦的全部详细设置（2026-12-17 从主界面第一行移入本窗口）：
  1. 连接方式：启用状态（只读，随主界面「ESP32麦」勾选刷新）+ IP/端口
     + 「测试连接」按钮 + 连接状态实时显示（2s 轮询常驻采集）。
  2. 噪音检测：「采样环境噪音(3s)」+ 「环境噪音降噪」复选框 + 状态标签。

样式参照「手机连接」窗口（main_window._show_phone_connect）：QDialog + 分组 + 关闭按钮。

启用主开关 = 主界面第一行「ESP32麦」复选框（input_source=="esp32"），本窗口不重复设启用。
IP/端口改动自动保存并重启常驻采集（engine.restart_esp32_capture）；噪音采样/降噪与 engine 联动。
"""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QGroupBox, QLabel, QLineEdit, QSpinBox, QPushButton,
    QCheckBox, QMessageBox,
)

from .. import paths
from ..i18n import tr


class Esp32SettingsDialog(QDialog):
    # 跨线程结果信号（后台线程 → 主线程更新 UI）
    _esp32_test_done = Signal(str)        # 测试连接错误消息（空=成功）
    _noise_sample_done = Signal(object)   # (noise, db) 或 None

    def __init__(self, cfg, engine, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.engine = engine
        self._loading = False   # refresh() 填充控件时置 True，抑制 toggled 误弹窗
        self.setWindowTitle(tr("ESP32 连接设置"))
        self.setMinimumWidth(430)
        # ESP32 连接状态轮询（2s）：启用 ESP32 时运行（2026-12-17 任务书）
        self._esp32_timer = QTimer(self)
        self._esp32_timer.setInterval(2000)
        self._esp32_timer.timeout.connect(self._update_esp32_status)
        self._esp32_test_done.connect(self._on_esp32_test_done)
        self._noise_sample_done.connect(self._on_noise_sample_done)
        self._build()
        self.refresh()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        # ---- 连接方式 ----
        conn_box = QGroupBox(tr("连接方式"))
        conn_form = QFormLayout(conn_box)
        self.enabled_lbl = QLabel()
        self.host_edit = QLineEdit()
        self.host_edit.setPlaceholderText("192.168.0.50")
        self.host_edit.setFixedWidth(160)
        self.host_edit.setToolTip(tr("ESP32 无线麦 IP 地址（ESP32-S3 热点模式下一般为 192.168.0.50）"))
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(8080)
        self.port_spin.setFixedWidth(80)
        self.port_spin.setToolTip(tr("ESP32 TCP 推流端口（固件 W1 默认 8080）"))
        self.test_btn = QPushButton(tr("测试连接"))
        self.test_btn.setToolTip(tr("用当前 IP/端口尝试连接 ESP32（2 秒超时），连接后立即断开。\n"
                                    "只检测连通性，不影响下方常驻采集线程。"))
        self.test_btn.clicked.connect(self._on_test_clicked)
        self.status_lbl = QLabel()
        self.status_lbl.setStyleSheet("font-size:12px; color:#aaaaaa;")
        # 端口 + 测试连接 + 状态放同一行（紧凑）
        port_row = QHBoxLayout()
        port_row.setSpacing(6)
        port_row.addWidget(self.port_spin)
        port_row.addWidget(self.test_btn)
        port_row.addWidget(self.status_lbl)
        port_row.addStretch(1)
        conn_form.addRow(tr("启用状态："), self.enabled_lbl)
        conn_form.addRow(tr("IP 地址："), self.host_edit)
        conn_form.addRow(tr("端口 / 测试："), port_row)
        lay.addWidget(conn_box)

        # ---- 噪音检测 ----
        noise_box = QGroupBox(tr("噪音检测"))
        noise_form = QFormLayout(noise_box)
        self.noise_denoise_chk = QCheckBox(tr("环境噪音降噪（谱减，用采样到的噪音频谱）"))
        self.noise_denoise_chk.setToolTip(tr(
            "勾选后，音频先经现有带通+软门降噪，再按「采样环境噪音」得到的噪音频谱做谱减降噪。\n"
            "未采样时勾选无效（提示请先采样）。默认关闭，无副作用。"))
        self.noise_denoise_chk.toggled.connect(self._on_noise_denoise_toggled)
        self.sample_btn = QPushButton(tr("采样环境噪音(3s)"))
        self.sample_btn.setToolTip(tr(
            "从当前激活音源（ESP32/本机mic）采样约 3 秒环境噪音，计算噪音频谱并保存到用户数据目录。\n"
            "采样期间音频不会喂给识别（避免误识别），完成后可开启上方「环境噪音降噪」。"))
        self.sample_btn.clicked.connect(self._on_sample_clicked)
        self.noise_status_lbl = QLabel()
        self.noise_status_lbl.setStyleSheet("font-size:12px; color:#aaaaaa;")
        noise_form.addRow("", self.noise_denoise_chk)
        noise_form.addRow("", self.sample_btn)
        noise_form.addRow(tr("状态："), self.noise_status_lbl)
        lay.addWidget(noise_box)

        # ---- 关闭 ----
        close_btn = QPushButton(tr("关闭"))
        close_btn.clicked.connect(self.accept)
        lay.addWidget(close_btn, 0, Qt.AlignRight)

        # 自动保存：IP/端口改动 → 写回配置 + 重启常驻采集
        self.host_edit.editingFinished.connect(self._apply_conn)
        self.port_spin.valueChanged.connect(lambda _v: self._apply_conn())

    def refresh(self):
        """从配置填充控件 + 刷新启用状态/连接状态/噪音状态。"""
        print(f"[esp32ui] refresh: input_source={self.cfg.input_source} "
              f"host={self.cfg.esp32_host}:{self.cfg.esp32_port} "
              f"denoise={getattr(self.cfg, 'noise_denoise_enabled', False)}",
              flush=True)
        self._loading = True
        try:
            c = self.cfg
            self.host_edit.setText(c.esp32_host)
            self.port_spin.setValue(int(c.esp32_port))
            self.noise_denoise_chk.setChecked(c.noise_denoise_enabled)
        finally:
            self._loading = False
        self._update_enabled_state()
        self._update_noise_status()
        self._update_esp32_status()
        # 已启用 ESP32 时轮询常驻采集连接状态，否则停止
        if self.cfg.input_source == "esp32":
            self._esp32_timer.start()
        else:
            self._esp32_timer.stop()

    # ---- 启用状态 / IP端口 ----
    def _update_enabled_state(self):
        """启用状态只读：由主界面「ESP32麦」勾选（input_source）决定。"""
        if self.cfg.input_source == "esp32":
            self.enabled_lbl.setText(tr("启用中（主界面已勾选「ESP32麦」）"))
            self.enabled_lbl.setStyleSheet("color:#2ecc71; font-weight:bold;")
        else:
            self.enabled_lbl.setText(tr("未启用（请到主界面勾选「ESP32麦」）"))
            self.enabled_lbl.setStyleSheet("color:#aaaaaa;")

    def _apply_conn(self):
        """IP/端口改动 → 写回配置 + 保存 + 重启常驻采集（新地址立即生效）。"""
        if self._loading:
            return
        c = self.cfg
        host = self.host_edit.text().strip() or "192.168.0.50"
        port = int(self.port_spin.value() or 8080)
        changed = (host != c.esp32_host or port != c.esp32_port)
        c.esp32_host = host
        c.esp32_port = port
        c.save()
        print(f"[esp32ui] _apply_conn: {host}:{port} changed={changed}", flush=True)
        if changed:
            try:
                self.engine.restart_esp32_capture()
            except Exception as e:
                print(f"[esp32] 重启常驻采集失败: {e}", flush=True)

    # ---- 连接状态 / 测试连接 ----
    def _set_status(self, text, color):
        """设置连接状态标签文本与颜色（空 color=默认灰）。"""
        if color:
            self.status_lbl.setText(text)
            self.status_lbl.setStyleSheet(
                f"font-size:12px; font-weight:bold; color:{color};")
        else:
            self.status_lbl.setText(text)
            self.status_lbl.setStyleSheet("font-size:12px; color:#aaaaaa;")

    def _on_test_clicked(self):
        """「测试连接」：短连接（连上即断开），后台线程执行，不干扰常驻采集。"""
        host = self.host_edit.text().strip() or "192.168.0.50"
        port = int(self.port_spin.value() or 8080)
        print(f"[esp32ui] 测试连接: {host}:{port}", flush=True)
        self._set_status(tr("检测中…"), "#aaaaaa")
        self.test_btn.setEnabled(False)

        def _worker():
            import socket as _sock
            msg = ""
            try:
                with _sock.create_connection((host, port), timeout=2.0):
                    pass
                msg = ""   # 连接成功
            except _sock.timeout:
                msg = tr("连接超时（%s:%s 无响应）") % (host, port)
            except ConnectionRefusedError:
                msg = tr("连接被拒绝（%s:%s）") % (host, port)
            except _sock.gaierror:
                msg = tr("无法解析主机 %s") % host
            except OSError as e:
                msg = tr("连接失败: %s") % e
            except Exception as e:   # 兜底：任何异常都不许弄死线程/程序
                msg = tr("测试异常: %s: %s") % (type(e).__name__, e)
                print(f"[esp32ui] 测试线程异常: {msg}", flush=True)
            self._esp32_test_done.emit(msg)

        import threading
        threading.Thread(target=_worker, daemon=True).start()

    def _on_esp32_test_done(self, msg):
        """测试连接结果 → 更新状态标签（信号回主线程，恢复按钮）。"""
        print(f"[esp32ui] 测试结果: {'成功' if not msg else msg}", flush=True)
        self.test_btn.setEnabled(True)
        if msg:
            self._set_status(tr("未连接"), "#e74c3c")
            self.status_lbl.setToolTip(msg)
        else:
            self._set_status(tr("已连接"), "#2ecc71")
            self.status_lbl.setToolTip(tr("测试连接成功（连通性正常）"))

    def _update_esp32_status(self):
        """按引擎常驻采集实际连接状态刷新标签（启动/轮询共用）。"""
        try:
            ok = self.engine.is_esp32_connected()
        except Exception:
            ok = False
        if ok != getattr(self, "_last_esp32_ok", None):   # 只在状态翻转时记日志
            self._last_esp32_ok = ok
            print(f"[esp32ui] 常驻采集状态 → {'已连接' if ok else '未连接'}",
                  flush=True)
        if ok:
            self._set_status(tr("已连接"), "#2ecc71")
            self.status_lbl.setToolTip(tr("常驻采集已连接 ESP32"))
        else:
            self._set_status(tr("未连接"), "#e74c3c")
            self.status_lbl.setToolTip(tr("常驻采集未连接（可点「测试连接」手动检测）"))

    # ---- 噪音检测 ----
    def _has_noise_profile(self):
        """噪音频谱文件是否存在（配置指定路径或用户数据目录 noise_profile.npz）。"""
        try:
            p = (getattr(self.cfg, "noise_profile_path", "") or "").strip()
            if not p:
                p = str(paths.USER_DIR / "noise_profile.npz")
            import os
            return os.path.isfile(p)
        except Exception:
            return False

    def _update_noise_status(self):
        """刷新噪音状态标签：未采样 / 已采样。"""
        if self._has_noise_profile():
            self.noise_status_lbl.setText(tr("已采样（可开启上方降噪）"))
            self.noise_status_lbl.setStyleSheet("font-size:12px; color:#2ecc71;")
        else:
            self.noise_status_lbl.setText(tr("未采样"))
            self.noise_status_lbl.setStyleSheet("font-size:12px; color:#aaaaaa;")

    def _on_noise_denoise_toggled(self, checked):
        """「环境噪音降噪」复选框：写回配置 + 保存；开启但未采样 → 提示（不阻断）。"""
        if self._loading:
            return
        print(f"[esp32ui] 环境噪音降噪 → {checked}", flush=True)
        self.cfg.noise_denoise_enabled = bool(checked)
        self.cfg.save()
        if checked and not self._has_noise_profile():
            QMessageBox.information(self, tr("环境噪音降噪"),
                tr("已开启环境噪音降噪，但尚未采样噪音频谱。\n\n"
                   "请先点击「采样环境噪音(3s)」获取噪音频谱，否则降噪暂不生效。"))

    def _on_sample_clicked(self):
        """「采样环境噪音(3s)」：禁用按钮 + 后台线程采样，完成更新状态。"""
        print("[esp32ui] 开始采样环境噪音(3s)", flush=True)
        self.sample_btn.setEnabled(False)
        self.sample_btn.setText(tr("采集中…"))
        self.noise_status_lbl.setText(tr("采集中…"))
        self.noise_status_lbl.setStyleSheet("font-size:12px; color:#aaaaaa;")

        def _worker():
            try:
                result = self.engine.sample_environment_noise(seconds=3.0)
            except Exception as e:
                result = None
                print(f"[esp32] 采样环境噪音失败: {e}")
            self._noise_sample_done.emit(result)

        import threading
        threading.Thread(target=_worker, daemon=True).start()

    def _on_noise_sample_done(self, result):
        """采样完成（信号回主线程）：恢复按钮 + 更新状态标签。result=(noise, db) 或 None。"""
        print(f"[esp32ui] 采样完成: {'失败' if result is None else f'底噪 {result[1]:.1f} dBFS'}",
              flush=True)
        self.sample_btn.setEnabled(True)
        self.sample_btn.setText(tr("采样环境噪音(3s)"))
        if result is None:
            self.noise_status_lbl.setText(tr("采样失败（音源无数据）"))
            self.noise_status_lbl.setStyleSheet("font-size:12px; color:#e74c3c;")
            QMessageBox.warning(self, tr("采样环境噪音"),
                tr("采样失败：音源无数据或采样超时。\n请确认已选择有效音源（ESP32麦/本机mic）且正在采集。"))
            return
        noise, db = result
        self.noise_status_lbl.setText(tr("已采样(底噪 %s dBFS)") % (f"{db:.1f}"))
        self.noise_status_lbl.setStyleSheet("font-size:12px; color:#2ecc71;")
        QMessageBox.information(self, tr("采样环境噪音"),
            tr("环境噪音采样完成（约 3 秒）。\n\n底噪：%s dBFS\n\n"
               "已保存噪音频谱，可勾选「环境噪音降噪」启用谱减降噪。") % (f"{db:.1f}"))

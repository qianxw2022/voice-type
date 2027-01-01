# -*- coding: utf-8 -*-
"""「手机连接」窗口（2026-12-31 扫码配对版）：电脑端显示二维码，手机扫一扫自动配对。

二维码内容 = ws://<电脑IP>:<ws_port>（手机「手机麦克风」扫一扫即自动连到电脑、
开始广播音频；电脑端 PhoneServer 接收并喂给 engine）。避免手动输入地址、
手机端无需显示本机 IP。

2026-12-31 用户要求（电脑端同手机端）：手机扫码配对成功（连上并开始广播音频）后，
本窗口自动关闭、回到主界面，并提示「配对成功」。
"""
from PySide6.QtCore import Qt, QObject, Signal, QTimer
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton

from .. import qr, server
from ..i18n import tr


class _Bridge(QObject):
    """把 WS 线程的回调通过 Qt 信号送到 UI 线程。"""
    paired = Signal()
    status = Signal(str)


def show_phone_connect(cfg, engine=None, parent=None, on_paired=None):
    """弹出「手机连接」二维码窗口（模态，关闭即返回）。

    engine.phone_server 存在时订阅「手机已连上」回调：配对成功 → 提示并自动关闭。

    on_paired（可选）：配对成功后回调（在主/UI 线程调用）。2026-12-31 用户要求
    手机扫码配对成功后，主界面「手机」复选框自动勾选（音源切到手机）。
    """
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr("手机扫码配对"))
    dlg.setMinimumWidth(380)
    lay = QVBoxLayout(dlg)

    top = QHBoxLayout()
    qr_label = QLabel(tr("二维码"))
    qr_label.setFixedSize(150, 150)
    qr_label.setAlignment(Qt.AlignCenter)
    qr_label.setStyleSheet("border:1px solid #ccc;")
    top.addWidget(qr_label, 0)

    info = QVBoxLayout()
    ip = server.get_lan_ip()
    ws_url = f"ws://{ip}:{cfg.ws_port}"
    ws_label = QLabel(tr("电脑地址：") + ws_url)
    ws_label.setWordWrap(True)
    tip = QLabel(tr("打开手机「手机麦克风」→ 点「扫码配对」→ 扫上方二维码，\n"
                    "手机连上后本窗口会自动关闭。"))
    tip.setWordWrap(True)
    tip.setStyleSheet("color:#888;")
    info.addWidget(ws_label)
    info.addWidget(tip)
    info.addStretch(1)
    top.addLayout(info, 1)
    lay.addLayout(top)

    # 配对状态行（默认隐藏，配对成功后显示）
    status = QLabel("")
    status.setWordWrap(True)
    status.setStyleSheet("color:#4CAF50; font-weight:bold;")
    status.hide()
    lay.addWidget(status)

    close_btn = QPushButton(tr("关闭"))
    close_btn.clicked.connect(dlg.accept)
    lay.addWidget(close_btn, 0, Qt.AlignRight)

    try:
        pix = qr.make_qr_pixmap(ws_url)
        qr_label.setFixedSize(pix.width() + 8, pix.height() + 8)
        qr_label.setPixmap(pix)
    except Exception:
        qr_label.setText(tr("二维码失败"))

    # 订阅「手机已连上」回调 → 提示 + 自动关闭（回主界面）
    bridge = _Bridge()
    phone_server = getattr(engine, "phone_server", None) if engine else None
    closed = {"done": False}

    def _on_paired():
        bridge.paired.emit()

    def _on_status(msg):
        bridge.status.emit(msg)

    def _close_later():
        if not closed["done"]:
            closed["done"] = True
            dlg.accept()

    bridge.paired.connect(lambda: _on_status(tr("配对成功，手机已连接，正在接收音频")))
    bridge.status.connect(lambda m: (status.setText(m), status.show()))
    bridge.paired.connect(lambda: QTimer.singleShot(1200, _close_later))
    # 2026-12-31 用户要求：配对成功后自动勾选主界面「手机」复选框（音源切到手机）。
    # 经 bridge.paired（_Bridge 活在 UI 线程）投递，回调在 UI 线程执行。
    if callable(on_paired):
        bridge.paired.connect(lambda: on_paired())

    if phone_server is not None:
        if hasattr(phone_server, "add_connected_listener"):
            phone_server.add_connected_listener(_on_paired)
        else:
            phone_server.on_phone_connected = _on_paired
        # 2027-01-01 修复：手机可能已经连着（上次扫码/自动重连后连接仍在），
        # 此时不会有「新连接首帧」事件 → 旧代码窗口永远不关、也不切音源。
        if getattr(phone_server, "phone_connected", False):
            _on_paired()

    def _cleanup():
        # 窗口关闭：解除订阅（避免残留回调触发已销毁的对话框）
        if phone_server is not None:
            if hasattr(phone_server, "remove_connected_listener"):
                phone_server.remove_connected_listener(_on_paired)
            elif phone_server.on_phone_connected is _on_paired:
                phone_server.on_phone_connected = None

    dlg.finished.connect(lambda _: _cleanup())
    dlg.exec()
    return dlg

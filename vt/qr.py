# -*- coding: utf-8 -*-
"""二维码生成：编码 ws://IP:port，供手机扫码连接。"""
import io

import qrcode
from qrcode.constants import ERROR_CORRECT_M


def make_qr_pixmap(payload: str):
    """生成二维码 QPixmap（供 UI 显示）。"""
    qr = qrcode.QRCode(version=1, error_correction=ERROR_CORRECT_M, box_size=6, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    from PySide6.QtGui import QPixmap
    pix = QPixmap()
    pix.loadFromData(buf.getvalue(), "PNG")
    return pix


def make_qr_png_bytes(payload: str) -> bytes:
    qr = qrcode.QRCode(version=1, error_correction=ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    # qrcode 默认输出 1-bit(mode=1) PNG，部分 Android BitmapFactory 解码异常
    # （实测手机端显示为纯白矩形）。转成标准 RGB 后各端解码一致。
    if getattr(img, "mode", None) != "RGB":
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

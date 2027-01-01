# -*- coding: utf-8 -*-
"""字幕设置对话框：字体 / 字号 / 颜色 / 加粗（改动即自动保存并即时生效）。"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QComboBox, QSpinBox, QPushButton, QCheckBox, QColorDialog,
)

from ..config import Config
from ..i18n import tr


class SubtitleSettingsDialog(QDialog):
    def __init__(self, cfg: Config, engine=None, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.engine = engine
        self.setWindowTitle(tr("字幕设置"))
        self.setMinimumWidth(380)
        # 深色主题（与主界面协调）
        self.setStyleSheet("""
            QDialog { background:#1e1e1e; }
            QLabel { color:#ffffff; }
            QComboBox, QSpinBox { background:#2a2a2a; color:#ffffff; border:1px solid #555;
                                  padding:3px 6px; }
            QComboBox QAbstractItemView { background:#2a2a2a; color:#ffffff; }
            QPushButton { background:#333333; color:#ffffff; border:1px solid #555555;
                          border-radius:4px; padding:5px 14px; }
            QPushButton:hover { background:#444444; }
            QCheckBox { color:#ffffff; }
        """)
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        form = QFormLayout()

        # 字体
        self.font_combo = QComboBox()
        fams = QFontDatabase.families()
        for fam in fams:
            self.font_combo.addItem(fam)
        if self.cfg.subtitle_font in fams:
            self.font_combo.setCurrentText(self.cfg.subtitle_font)
        else:
            self.font_combo.setCurrentText("Microsoft YaHei UI")
        form.addRow(tr("字体："), self.font_combo)

        # 字号
        self.size_spin = QSpinBox()
        self.size_spin.setRange(8, 48)
        self.size_spin.setValue(self.cfg.subtitle_size)
        form.addRow(tr("字号："), self.size_spin)

        # 加粗
        self.bold_chk = QCheckBox(tr("加粗"))
        self.bold_chk.setChecked(self.cfg.subtitle_bold)
        form.addRow("", self.bold_chk)

        # 颜色
        color_row = QHBoxLayout()
        self.color_btn = QPushButton()
        self._update_color_btn(self.cfg.subtitle_color)
        self.color_btn.clicked.connect(self._pick_color)
        color_row.addWidget(self.color_btn)
        color_row.addStretch(1)
        form.addRow(tr("颜色："), color_row)

        lay.addLayout(form)

        # 预览
        self.preview = QLabel(tr("字幕预览：你好世界 123"))
        self.preview.setObjectName("vp_preview")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedHeight(46)
        self.preview.setStyleSheet(
            "background:#000; color:#fff; border:1px solid #444; font-size:14px;")
        lay.addWidget(self.preview)
        self._update_preview()

        self.font_combo.currentTextChanged.connect(self._on_change)
        self.size_spin.valueChanged.connect(self._on_change)
        self.bold_chk.toggled.connect(self._on_change)

        # 按钮：设置改动即自动保存，故只保留「关闭」
        btn_row = QHBoxLayout()
        close_btn = QPushButton(tr("关闭"))
        close_btn.clicked.connect(self.accept)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

    def _on_change(self):
        """任一设置变化：刷新预览 + 自动保存并即时生效。"""
        self._update_preview()
        self._apply_save()

    def _update_color_btn(self, color):
        self.color_btn.setText(color)
        self.color_btn.setStyleSheet(
            f"background:{color}; color:{'#000' if QColor(color).lightness() > 128 else '#fff'};"
            "border:1px solid #555; padding:4px 14px;")

    def _pick_color(self):
        col = QColorDialog.getColor(QColor(self.cfg.subtitle_color), self, tr("选择字幕颜色"))
        if col.isValid():
            self.cfg.subtitle_color = col.name()
            self._update_color_btn(self.cfg.subtitle_color)
            self._update_preview()
            self._apply_save()

    def _update_preview(self):
        f = QFont(self.font_combo.currentText(), self.size_spin.value())
        f.setBold(self.bold_chk.isChecked())
        self.preview.setFont(f)
        self.preview.setStyleSheet(
            f"background:#000; color:{self.cfg.subtitle_color};"
            "border:1px solid #444; font-size:" + str(self.size_spin.value()) + "px;")

    def _apply_save(self):
        """自动保存字幕设置并即时刷新字幕浮窗（无需点按钮）。"""
        self.cfg.subtitle_font = self.font_combo.currentText()
        self.cfg.subtitle_size = self.size_spin.value()
        self.cfg.subtitle_bold = self.bold_chk.isChecked()
        self.cfg.save()
        # 即时刷新字幕窗口（若有 engine）
        if self.engine is not None:
            try:
                if hasattr(self.engine, "subtitle"):
                    self.engine.subtitle.set_text(self.engine.subtitle._text)
            except Exception:
                pass

# -*- coding: utf-8 -*-
"""同音字白名单管理窗口（文件 → 同音字白名单）。

同音字是语音输入法的共性问题（「重新」→「冲薪」、「在」→「再」）。白名单是
**活的词表**：这里加入的词，识别出同音字时一律优先用白名单里的写法。
- 加入/粘贴/批量导入（一行一词，或一行多个用空格、逗号、顿号分隔）
- 删除（选中一个或多个）/ 全部清除
- 导出成 txt 便于备份；文件本身就在用户数据目录，随时可用记事本编辑

数据存 {用户数据目录}/vt_whitelist.json，重装软件/系统都保留。
"""
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QMessageBox, QFileDialog,
)

from ..config import Config
from .. import whitelist as wl
from ..i18n import tr


class WhitelistDialog(QDialog):
    """白名单管理窗口：加入/删除/导入/导出，改动即时生效（无需重启）。"""

    changed = Signal()          # 词表有变化（增/删/清空/导入）

    COLS = ("词语", "拼音", "加入时间", "来源")
    W = (220, 200, 150, 100)

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.mgr = wl.WHITELIST
        self.setWindowTitle(tr("同音字白名单"))
        self.setMinimumSize(700, 480)
        self.setStyleSheet("""
            QDialog { background:#1e1e1e; }
            QLabel  { color:#ffffff; }
            QLineEdit { background:#2b2b2b; color:#ffffff; border:1px solid #555555;
                        border-radius:3px; padding:4px 8px; }
            QPushButton { background:#333333; color:#ffffff; border:1px solid #555555;
                          border-radius:3px; padding:5px 12px; }
            QPushButton:hover  { background:#3f3f3f; }
            QPushButton:disabled { color:#888888; }
            QTableWidget { background:#252525; color:#ffffff; gridline-color:#3a3a3a;
                           alternate-background-color:#2a2a2a; border:1px solid #3a3a3a; }
            QHeaderView::section { background:#333333; color:#ffffff;
                                   border:1px solid #444444; padding:4px; }
            QMessageBox { background:#2b2b2b; color:#ffffff; }
            QMessageBox QPushButton { background:#333333; color:#ffffff;
                                      border:1px solid #555555; padding:5px 16px; }
        """)
        self._build()
        self.refresh()

    # ---- 界面 ----
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        tip = QLabel(tr(
            "同音字是语音输入法的共性问题。把常写错的字加进白名单，"
            "识别出同音字时一律优先用这里的写法（长词优先，同长度后加入的优先）。\n"
            "例：加了「重新」后，说出来的「冲薪 / 中芯」都会变成「重新」。"))
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#c8c8c8; font-size:12px;")
        lay.addWidget(tip)

        # 加入一行
        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(tr("输入一个或多个词，用逗号/斜杠/空格分隔，如：重新，麦克风 / 声纹"))
        self.edit.returnPressed.connect(self._on_add)
        add_btn = QPushButton(tr("加入"))
        add_btn.setMinimumWidth(76)
        add_btn.clicked.connect(self._on_add)
        paste_btn = QPushButton(tr("粘贴剪贴板"))
        paste_btn.setToolTip(tr("把剪贴板里的词（空格/逗号/换行分隔）一次加入"))
        paste_btn.clicked.connect(self._on_paste)
        add_row.addWidget(self.edit, 1)
        add_row.addWidget(add_btn)
        add_row.addWidget(paste_btn)
        lay.addLayout(add_row)

        # 词表
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([tr(c) for c in self.COLS])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        for i, w in enumerate(self.W):
            self.table.setColumnWidth(i, w)
        hh.setStretchLastSection(True)
        lay.addWidget(self.table, 1)

        # 操作行
        act = QHBoxLayout()
        act.setSpacing(6)
        self.count_lbl = QLabel(tr("共 0 词"))
        self.count_lbl.setStyleSheet("color:#c8c8c8;")
        del_btn = QPushButton(tr("删除所选"))
        del_btn.clicked.connect(self._on_delete)
        clear_btn = QPushButton(tr("全部清除"))
        clear_btn.clicked.connect(self._on_clear)
        imp_btn = QPushButton(tr("批量导入…"))
        imp_btn.setToolTip(tr("从 txt 文件导入：一行一个或多个词"))
        imp_btn.clicked.connect(self._on_import)
        exp_btn = QPushButton(tr("导出…"))
        exp_btn.setToolTip(tr("导出成 txt 便于备份或编辑"))
        exp_btn.clicked.connect(self._on_export)
        close_btn = QPushButton(tr("关闭"))
        close_btn.clicked.connect(self.accept)
        act.addWidget(self.count_lbl)
        act.addStretch(1)
        for b in (del_btn, clear_btn, imp_btn, exp_btn, close_btn):
            act.addWidget(b)
        lay.addLayout(act)

    # ---- 数据展示 ----
    def refresh(self):
        """从词表重建表格（外部改动文件后也可调用）。"""
        words = self.mgr.words()
        self.table.setRowCount(len(words))
        for r, w in enumerate(words):
            info = self.mgr.get(w) or {}
            cells = (w, wl.pinyin_str(w, self.mgr.tone),
                     info.get("t", ""), info.get("s", ""))
            for c, txt in enumerate(cells):
                it = QTableWidgetItem(str(txt))
                if c == 0:
                    it.setForeground(QColor("#ffffff"))
                else:
                    it.setForeground(QColor("#b0b0b0"))
                self.table.setItem(r, c, it)
        self.count_lbl.setText(tr("共 %d 词") % len(words))

    # ---- 操作 ----
    def _selected_words(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        out = []
        for r in rows:
            it = self.table.item(r, 0)
            if it:
                out.append(it.text())
        return out

    def _on_add(self):
        raw = self.edit.text().strip()
        self.edit.clear()
        if not raw:
            return
        # 一次可输入多个词，逗号/斜杠/空格/顿号/分号分隔 → 自动拆分加入
        words = wl.parse_words(raw)
        if not words:
            self.count_lbl.setText(tr("没有可加入的词（需是纯词，含标点的会被拆开或忽略）"))
            return
        n = self.mgr.add_many(words, "手动添加")
        self._after_change()
        if n:
            self.count_lbl.setText(tr("已加入 %d 个新词，共 %d 词") % (n, len(self.mgr)))
        else:
            self.count_lbl.setText(tr("这些词都已存在（或含标点被忽略），未新增"))

    def _on_paste(self):
        try:
            import pyperclip
            text = (pyperclip.paste() or "").strip()
        except Exception:
            text = self.edit.text()
        if not text:
            self.count_lbl.setText(tr("剪贴板里没有内容"))
            return
        n = self.mgr.add_many(wl.parse_words(text), "粘贴加入")
        self._after_change()
        self.count_lbl.setText(tr("粘贴加入 %d 个新词") % n
                               + ("" if n else tr("（其余已存在）"))
                               + tr("，共 %d 词") % len(self.mgr))

    def _on_delete(self):
        words = self._selected_words()
        if not words:
            self._hint(tr("先在表格里选中要删的词"))
            return
        for w in words:
            self.mgr.remove(w)
        self._after_change()
        self._hint(tr("已删除 %d 个词") % len(words))

    def _on_clear(self):
        if not len(self.mgr):
            return
        ret = QMessageBox.question(
            self, tr("同音字白名单"),
            tr("确定清空全部 %d 个词？\n（词表文件仍在用户数据目录，可用记事本查看）") % len(self.mgr),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self.mgr.clear()
        self._after_change()
        self._hint(tr("已清空"))

    def _on_import(self):
        f, _ = QFileDialog.getOpenFileName(
            self, tr("选择词表文件"), "", tr("文本文件 (*.txt);;所有文件 (*)"))
        if not f:
            return
        try:
            with open(f, "r", encoding="utf-8", errors="ignore") as fh:
                text = fh.read()
        except Exception as e:
            self._hint(tr("读取失败：%s") % e)
            return
        n = self.mgr.add_many(wl.parse_words(text), "批量导入")
        self._after_change()
        self._hint(tr("导入完成，新增 %d 个词") % n)

    def _on_export(self):
        f, _ = QFileDialog.getSaveFileName(
            self, tr("导出词表"), "vt_whitelist.txt", tr("文本文件 (*.txt)"))
        if not f:
            return
        lines = []
        for w in self.mgr.words():
            info = self.mgr.get(w) or {}
            lines.append(f"{w}\t{info.get('t', '')}\t{info.get('s', '')}")
        try:
            with open(f, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
        except Exception as e:
            self._hint(tr("导出失败：%s") % e)
            return
        self._hint(tr("已导出 %d 词 → %s") % (len(lines), f))

    def _hint(self, text):
        """状态提示（不弹窗打断，避免打断连续操作）。"""
        self.count_lbl.setText(text)

    def _after_change(self):
        self.refresh()
        self.changed.emit()
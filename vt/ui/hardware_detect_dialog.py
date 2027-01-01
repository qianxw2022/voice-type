# -*- coding: utf-8 -*-
"""硬件检测对话框（文件菜单 → 硬件检测）。

判断当前硬件适配模型的情况，给出建议；硬件配置较低时建议只开基本模型
（仅保留语音识别 ASR，关闭标点/语义/唤醒/声纹等高开销模型）。

2026-12-31 用户需求：thinkpad 8GB 内存实测标点模型(285MB)加载内存不足
(Protobuf parsing failed)，暴露"硬件与模型适配"缺乏指导 → 新增本功能。

检测用标准库（ctypes/注册表/shutil），不引入 psutil，避免打包体积膨胀。
"""
import ctypes
import os
import platform
import shutil

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel,
    QPushButton, QMessageBox, QGridLayout, QFrame,
)

from .. import paths
from ..config import Config
from ..i18n import tr


# ---------------------------------------------------------------- 硬件检测
class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _mem_info():
    """返回 (总内存MB, 可用内存MB)。失败返回 (0, 0)。"""
    try:
        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(st)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return st.ullTotalPhys / 1048576.0, st.ullAvailPhys / 1048576.0
    except Exception:
        return 0.0, 0.0


def _cpu_name():
    """返回 CPU 型号（注册表 ProcessorNameString）。"""
    try:
        import winreg
        with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except Exception:
        return platform.processor() or tr("未知 CPU")


def _disk_free_mb():
    """模型目录所在盘剩余 MB。"""
    try:
        return shutil.disk_usage(str(paths.MODELS_DIR)).free / 1048576.0
    except Exception:
        return -1.0


def detect_hardware():
    """检测硬件，返回 dict：cpu_name / cpu_cores / mem_total_mb / mem_free_mb /
    disk_free_mb / grade / grade_name / score。"""
    mem_total, mem_free = _mem_info()
    cores = os.cpu_count() or 0
    disk = _disk_free_mb()

    # 评分：内存为主、核心为辅（上限 7 分，保证顶级配置能判高配）
    mem_pts = (4 if mem_total >= 32768 else
               3 if mem_total >= 16384 else
               2 if mem_total >= 8192 else 1)
    cpu_pts = (3 if cores >= 16 else
               2 if cores >= 8 else
               1 if cores >= 4 else 0)
    score = mem_pts + cpu_pts

    if score >= 6:
        grade, grade_name = "high", tr("高配")
    elif score >= 4:
        grade, grade_name = "mid", tr("中配")
    else:
        grade, grade_name = "low", tr("低配")

    return {
        "cpu_name": _cpu_name(),
        "cpu_cores": cores,
        "mem_total_mb": mem_total,
        "mem_free_mb": mem_free,
        "disk_free_mb": disk,
        "grade": grade,
        "grade_name": grade_name,
        "score": score,
    }


# ---------------------------------------------------------------- 建议
# 模型开关 → (显示名, 内存开销MB, 说明)
MODEL_OPTIONS = [
    ("bilingual",        "中英混合识别", 163, "双语模型，CPU 稍高；纯中文可用 zh-int8 更省"),
    ("punct_enabled",    "标点恢复",     285, "自动补逗号句号；285MB 大模型，低内存易不足"),
    ("semantic_enabled", "语义指令",      23, "语音指令识别（bge-small-zh）"),
    ("enable_kws",       "语音唤醒",       8, "KWS 唤醒词模型，体积小"),
    ("voiceprint_enabled", "声纹识别",    38, "说话人验证；需先注册声纹"),
]


def recommend(hw, cfg):
    """按硬件等级返回建议。

    rec: {字段: 建议值}；desc: 建议说明；grade: 等级。
    - 低配：只保留基本语音识别（ASR），其余全关。
    - 中配：识别 + 语义 + 唤醒；关闭高内存标点与声纹。
    - 高配：全开。
    """
    grade = hw["grade"]
    if grade == "low":
        rec = {
            "bilingual": False,
            "punct_enabled": False,
            "semantic_enabled": False,
            "enable_kws": False,
            "voiceprint_enabled": False,
        }
        desc = (tr("低配（内存/核心偏弱）：建议只保留<b>基本语音识别</b>，"
                   "关闭标点/语义/唤醒/声纹，把内存与 CPU 让给核心转写。"))
    elif grade == "mid":
        rec = {
            "bilingual": bool(getattr(cfg, "bilingual", False)),
            "punct_enabled": False,
            "semantic_enabled": True,
            "enable_kws": True,
            "voiceprint_enabled": False,
        }
        desc = (tr("中配：建议开启<b>识别 + 语义 + 唤醒</b>；"
                   "关闭高内存<b>标点恢复</b>（285MB）与<b>声纹</b>，"
                   "中英混合按当前设置保留。"))
    else:
        rec = {
            "bilingual": True,
            "punct_enabled": True,
            "semantic_enabled": True,
            "enable_kws": True,
            "voiceprint_enabled": bool(getattr(cfg, "voiceprint_enabled", False)),
        }
        desc = (tr("高配（内存/核心充足）：可<b>全部开启</b>（识别+双语+语义+标点+唤醒+声纹）。"))
    return rec, desc, grade


# ---------------------------------------------------------------- 对话框
class HardwareDetectDialog(QDialog):
    """显示硬件信息 + 模型适配建议；「应用建议」一键写回配置。"""

    def __init__(self, cfg: Config, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._hw = detect_hardware()
        self._rec, self._desc, self._grade = recommend(self._hw, cfg)

        self.setWindowTitle(tr("硬件检测 · 模型适配建议"))
        self.setModal(True)
        self.setMinimumWidth(640)

        root = QVBoxLayout(self)
        title = QLabel(tr("<b>硬件检测 · 判断模型适配并给出建议</b>"))
        title.setStyleSheet("font-size:15px;")
        root.addWidget(title)

        root.addWidget(self._build_hw_box())
        root.addWidget(self._build_model_box())
        root.addWidget(self._build_advice_box())

        # 按钮
        btns = QHBoxLayout()
        btns.addStretch(1)
        apply_btn = QPushButton(tr("应用建议"))
        apply_btn.setDefault(True)
        apply_btn.clicked.connect(self._apply)
        close_btn = QPushButton(tr("关闭"))
        close_btn.clicked.connect(self.reject)
        btns.addWidget(apply_btn)
        btns.addWidget(close_btn)
        root.addLayout(btns)

    # ---- 硬件信息卡 ----
    def _build_hw_box(self):
        box = QGroupBox(tr("硬件信息"))
        g = QGridLayout(box)
        hw = self._hw
        g.setColumnStretch(1, 1)

        def add(row, label, value):
            lab = QLabel(label)
            lab.setStyleSheet("color:#666;")
            val = QLabel(value)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            g.addWidget(lab, row, 0)
            g.addWidget(val, row, 1)

        add(0, tr("CPU"), f"{hw['cpu_name']}")
        add(1, tr("核心数"), tr("%d 核") % hw["cpu_cores"])
        mem = (f"{hw['mem_total_mb'] / 1024:.1f} GB"
               + tr("（可用 %s）") % (f"{hw['mem_free_mb'] / 1024:.1f} GB")
               if hw["mem_total_mb"] else tr("未知"))
        add(2, tr("内存"), mem)
        disk = (f"{hw['disk_free_mb'] / 1024:.1f} GB" if hw["disk_free_mb"] >= 0
                else tr("未知"))
        add(3, tr("模型盘剩余"), f"{paths.MODELS_DIR}  " + tr("剩余 %s") % disk)
        add(4, tr("综合等级"), tr(hw["grade_name"]) + tr("（评分 %d）") % hw["score"])
        return box

    # ---- 模型适配卡 ----
    def _build_model_box(self):
        box = QGroupBox(tr("模型开关适配"))
        g = QGridLayout(box)
        g.setHorizontalSpacing(12)
        g.setColumnStretch(2, 1)

        head_cur = QLabel(tr("当前"))
        head_cur.setStyleSheet("color:#666;font-weight:bold;")
        head_rec = QLabel(tr("建议"))
        head_rec.setStyleSheet("color:#666;font-weight:bold;")
        g.addWidget(QLabel(tr("模型")), 0, 0)
        g.addWidget(head_cur, 0, 1)
        g.addWidget(head_rec, 0, 2)
        g.addWidget(QLabel(tr("内存 / 说明")), 0, 3)

        # 基本识别（ASR）固定保留
        asr_model = tr("中英双语") if getattr(self.cfg, "bilingual", False) \
            else (getattr(self.cfg, "asr_model", "") or tr("中文默认"))
        self._add_model_row(g, 1, tr("基本识别（必需）"), True, True,
                            tr("必需，不可关"), f"{asr_model}" + tr(" · 模型"))
        for i, (field, name, mb, note) in enumerate(MODEL_OPTIONS, start=2):
            cur = bool(getattr(self.cfg, field, False))
            rec = bool(self._rec.get(field, False))
            self._add_model_row(g, i, tr(name), cur, rec, f"{mb} MB", tr(note))

        return box

    def _add_model_row(self, g, row, name, cur, rec, mem, note):
        name_lab = QLabel(name)
        name_lab.setStyleSheet("font-weight:bold;")
        g.addWidget(name_lab, row, 0)
        cur_lab = QLabel(tr("✓ 开") if cur else tr("— 关"))
        cur_lab.setStyleSheet("color:#2e7d32;" if cur else "color:#999;")
        g.addWidget(cur_lab, row, 1)
        rec_lab = QLabel(tr("✓ 开") if rec else tr("— 关"))
        rec_lab.setStyleSheet("color:#c0392b;" if not rec else "color:#2e7d32;")
        g.addWidget(rec_lab, row, 2)
        note_lab = QLabel(f"{mem}   {note}")
        note_lab.setStyleSheet("color:#888;font-size:11px;")
        note_lab.setWordWrap(True)
        g.addWidget(note_lab, row, 3)

    # ---- 建议卡 ----
    def _build_advice_box(self):
        box = QGroupBox(tr("建议"))
        lay = QVBoxLayout(box)
        lab = QLabel(self._desc)
        lab.setWordWrap(True)
        lay.addWidget(lab)
        tip = QLabel(tr("提示：改动在「文件→设置」可见；模型加载于启动时，应用后建议重启程序完全生效。"))
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#888;font-size:11px;")
        lay.addWidget(tip)
        return box

    # ---- 应用建议 ----
    def _apply(self):
        try:
            for field, val in self._rec.items():
                if hasattr(self.cfg, field):
                    setattr(self.cfg, field, bool(val))
            self.cfg.save()
        except Exception as e:
            QMessageBox.warning(self, tr("保存失败"), str(e))
            return
        QMessageBox.information(
            self, tr("已应用"),
            tr("已按硬件建议更新模型开关配置。\n"
               "重启程序后完全生效（模型加载于启动时）。"))
        self.accept()

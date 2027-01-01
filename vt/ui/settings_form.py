# -*- coding: utf-8 -*-
"""设置表单（可复用组件）：主界面与「文件→设置」对话框共用。

内容：
  第一排复选框：语音播报 / 本机mic / 网络 / 声纹识别 / 字幕 / 中英混合
  （mic/phone 二选一互斥）；模型（ASR+精度+语义+标点）、快捷键与唤醒。
提供 refresh()（从配置填充）与 save()（写回配置+保存）。
控件变化自动触发 save()：无需「保存设置」按钮（2026-11-23 起）。

2026-12-29：ESP32 无线麦硬件尚未定型，按产品决策从主界面移除 ESP32 声音来源
（勾选框 + 文件菜单「ESP32连接设置」）；后端 esp32.py/engine 逻辑保留，硬件定型后可恢复。
"""
from PySide6.QtCore import Qt, Signal, QTimer
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QGroupBox, QCheckBox, QComboBox,
    QLineEdit, QFormLayout, QMessageBox, QLabel,
    QSpinBox, QDoubleSpinBox,
    QPushButton,
)

from .. import paths
from .. import i18n
from ..config import Config
from ..i18n import tr, tr2


class SettingsForm(QWidget):
    # 2027-01-01：勾选「英文界面」切换语言后发出（延迟到 save() 返回后再发，便于宿主重建界面）
    language_changed = Signal()

    def __init__(self, cfg: Config, engine, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.engine = engine
        self._loading = False   # refresh() 填充控件时置 True，抑制 toggled 误弹窗
        self._build()
        self.refresh()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        # 第一排：复选框（语音播报 / 本机mic / 网络 / 声纹识别 / 字幕 / 中英混合）
        # ——紧凑靠右，控件间零间隙
        row = QHBoxLayout()
        row.setSpacing(0)                 # 每两个控件之间无间隙（紧凑）
        self.voice_chk = QCheckBox(tr("语音播报"))
        self.mic_chk = QCheckBox(tr("本机mic"))
        # 「手机」复选框（2026-12-31 用户要求：加在「网络」之前）：勾选 = 音源从手机
        # 来（input_source="phone"，手机经 WS 推流）。与「网络」底层同源，仅入口不同，
        # 二者互斥、勾其一；phone_via 记录勾的是哪个，供 refresh 还原显示。
        self.mobile_chk = QCheckBox(tr("手机"))
        self.mobile_chk.setToolTip(tr(
            "手机当麦克风：手机连上后说话，文字注入本机输入框。\n"
            "勾选后输入音源从手机来（与「网络」同为一路音源，二者勾其一）。"))
        self.phone_chk = QCheckBox(tr("网络"))
        self.phone_chk.setToolTip(tr(
            "网络：接收网络音频流（WebSocket 端口 8090）注入文字，本机不采集麦克风。\n"
            "适合远程/异地语音输入：别的电脑（或手机）把音频经 WS 推过来，"
            "本机识别后注入当前输入框。\n"
            "新机器只需装好 vt 并勾选此项即可当接收端。"))
        self.vp_chk = QCheckBox(tr("声纹识别"))
        self.vp_status = QLabel()   # 注册状态标记：✓已注册 / ✗未注册
        self.sub_chk = QCheckBox(tr("字幕"))
        self.bilingual_chk = QCheckBox(tr("中英混合"))
        row.addStretch(1)                 # 弹性在前 → 控件紧凑靠右（右对齐）
        row.addWidget(self.voice_chk)
        row.addWidget(self.mic_chk)
        row.addWidget(self.mobile_chk)     # 「手机」在「网络」之前（2026-12-31 用户要求）
        row.addWidget(self.phone_chk)
        row.addWidget(self.vp_chk)
        row.addWidget(self.vp_status)
        row.addWidget(self.sub_chk)
        row.addWidget(self.bilingual_chk)
        lay.addLayout(row)
        # 互斥：三选一（本机mic / 手机 / 网络），勾一个取消另两个
        # 「手机」「网络」底层同为 input_source="phone"，只是 UI 入口不同（2026-12-31）
        self.mic_chk.toggled.connect(
            lambda on: on and (self.mobile_chk.setChecked(False), self.phone_chk.setChecked(False)))
        self.mobile_chk.toggled.connect(
            lambda on: on and (self.mic_chk.setChecked(False), self.phone_chk.setChecked(False)))
        self.phone_chk.toggled.connect(
            lambda on: on and (self.mic_chk.setChecked(False), self.mobile_chk.setChecked(False)))
        # 声纹识别：勾选时若从未注册过声纹 → 弹出注册窗口引导注册（2026-11-21）
        self.vp_chk.toggled.connect(self._on_vp_toggled)

        # 模型
        mdl_box = QGroupBox(tr("模型"))
        mdl_form = QFormLayout(mdl_box)
        self.asr_combo = QComboBox()
        self.asr_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        for _name, _disp in paths.list_asr_models():
            self.asr_combo.addItem(tr(_disp), _name)
            self.asr_combo.setItemData(self.asr_combo.count() - 1, tr(_disp), Qt.ToolTipRole)
        self.acc_combo = QComboBox()
        self.acc_combo.addItem(tr("快速（int8）"), False)
        self.acc_combo.addItem(tr("准确（fp32）"), True)
        self.semantic_chk = QCheckBox(tr("语义指令（发送/删除/换行/回车/空格/取消）"))
        self.punct_chk = QCheckBox(tr("自动标点（自动添加逗号/句号/空格）"))
        mdl_form.addRow(tr("语音识别模型："), self.asr_combo)
        mdl_form.addRow(tr("精度："), self.acc_combo)
        mdl_form.addRow("", self.semantic_chk)
        mdl_form.addRow("", self.punct_chk)
        lay.addWidget(mdl_box)

        # 同音字白名单（活的词表：同音时优先用白名单里的写法）
        wl_box = QGroupBox(tr("同音字白名单"))
        wl_form = QFormLayout(wl_box)
        self.whitelist_chk = QCheckBox(tr("同音字纠错（识别出同音字时优先用白名单里的写法）"))
        self.whitelist_tone_chk = QCheckBox(tr("声调一致（只有声调也相同才替换，更保守）"))
        self.whitelist_btn = QPushButton(tr("管理白名单…"))
        self.whitelist_btn.setToolTip(tr(
            "打开白名单管理窗口：加入 / 删除 / 批量导入 / 导出。\n"
            "例：加入「重新」后，说出来的「冲薪 / 中芯」都会变成「重新」。\n"
            "词表存在用户数据目录，可随时增删，也支持直接用记事本编辑。"))
        wl_form.addRow("", self.whitelist_chk)
        wl_form.addRow("", self.whitelist_tone_chk)
        wl_form.addRow("", self.whitelist_btn)
        lay.addWidget(wl_box)
        self.whitelist_btn.clicked.connect(self._open_whitelist)

        # 快捷键与唤醒
        key_box = QGroupBox(tr("快捷键与唤醒"))
        key_form = QFormLayout(key_box)
        self.hotkey_toggle = QLineEdit()
        self.hotkey_toggle.setPlaceholderText(tr("如 F2,F3,F4（多个用逗号或空格分隔）"))
        self.hotkey_toggle.setToolTip(tr(
            "可同时注册多个快捷键（逗号或空格分隔），如 F2,F3,F4。\n"
            "某软件里 F2 冲突时，可立即改用 F3/F4，不必重进设置重设。\n"
            "每个键都是「按住说话」：按下开始听写、松开停止并注入。"
        ))
        self.wake_words = QLineEdit()
        # 唤醒词：任选一个或自己输入（实际识别由模型 keywords.txt 词表决定）
        self.wake_words.setPlaceholderText(tr("任选一个或自己输入一个唤醒词"))
        self.wake_words.setToolTip(tr(
            "任选一个或自己输入一个唤醒词（空格分隔，可多个）。\n"
            "任意中文词都可以（ASR 唤醒识别，拼音容错）；默认「我说」。\n"
            "设置后即生效，说该词即可唤醒听写。"
        ))
        self.enable_kws = QCheckBox(tr("启用语音唤醒"))
        key_form.addRow(tr("激活快捷键（可多个）："), self.hotkey_toggle)
        key_form.addRow(tr("唤醒词："), self.wake_words)
        key_form.addRow("", self.enable_kws)
        # 语音结束后延时秒数（finish 补的尾静音）：调大保尾字但结束略慢，调小更快。
        # 范围 2.0~6.0s，步进 0.5。
        self.tail_delay_spin = QDoubleSpinBox()
        # 最小 2.0：实测低于约 2.5s 会丢尾字（1.0s 实测末尾字直接消失），
        # 故不允许调到 2.0 以下，避免误调丢字。
        self.tail_delay_spin.setRange(2.0, 6.0)
        self.tail_delay_spin.setSingleStep(0.5)
        self.tail_delay_spin.setDecimals(1)
        self.tail_delay_spin.setSuffix(tr(" 秒"))
        self.tail_delay_spin.setToolTip(tr(
            "语音结束后的补静音秒数（决定末尾字是否完整识别）。\n"
            "实测低于 2.5 秒会丢尾字，故下限 2.0；默认 3.0 最稳。\n"
            "2.5~3.0 稳妥且较快；再大只更慢不会更准。"))
        key_form.addRow(tr("语音结束后延时："), self.tail_delay_spin)
        lay.addWidget(key_box)

        # 其他：听写结束自动回车（从「快捷键与唤醒」移入）
        # 2027-01-01：分组标题与「英文界面」用双语标签（中文界面「其他设置（Other Settings）」
        # 「英文界面（English UI）」），英文用户在满屏中文时也能找到语言切换入口。
        other_box = QGroupBox(tr2("其他设置", "Other Settings"))
        other_form = QFormLayout(other_box)
        self.inject_enter = QCheckBox(tr("听写结束自动回车"))
        self.live_out = QCheckBox(tr("流式输出"))
        self.live_out.setToolTip(tr("勾选后边说边把文字实时注入目标应用；不勾选则听写结束后一次性注入"))
        # 开机启动（2026-12-21）：写入 HKCU Run，登录 Windows 后自动启动
        self.autostart_chk = QCheckBox(tr("开机启动"))
        self.autostart_chk.setToolTip(tr(
            "勾选后电脑开机登录 Windows 自动启动本程序（写入当前用户启动项，"
            "不需要管理员权限）。\n取消勾选即移除启动项。"))
        # 双语界面开关（2027-01-01）：勾选=English，取消=中文；写入 cfg.ui_lang，
        # 切换后 i18n.set_language 立即生效并发出 language_changed → 主界面立即重建刷新。
        self.lang_chk = QCheckBox(tr2("英文界面", "English UI"))
        self.lang_chk.setToolTip(tr("勾选=英文界面，取消=中文界面（切换后界面立即刷新）"))
        other_form.addRow("", self.lang_chk)
        other_form.addRow("", self.autostart_chk)
        other_form.addRow("", self.live_out)
        other_form.addRow("", self.inject_enter)
        lay.addWidget(other_box)

        lay.addStretch(1)

        self._wire_auto_save()

    def _wire_auto_save(self):
        """任一设置项变化即自动保存（2026-11-23 起：删「保存设置」按钮，改了就存）。

        复选框/下拉用即时信号；文本框用 editingFinished（回车或失焦才算改完，
        避免逐字输入时反复重建唤醒词/KWS）。
        """
        for _chk in (self.voice_chk, self.mic_chk, self.mobile_chk, self.phone_chk,
                     self.vp_chk, self.sub_chk, self.bilingual_chk, self.semantic_chk,
                     self.punct_chk, self.enable_kws, self.inject_enter,
                     self.live_out, self.whitelist_chk,
                      self.whitelist_tone_chk, self.autostart_chk, self.lang_chk):
            _chk.toggled.connect(lambda _on: self.save())
        self.asr_combo.currentIndexChanged.connect(lambda _i: self.save())
        self.acc_combo.currentIndexChanged.connect(lambda _i: self.save())
        self.hotkey_toggle.editingFinished.connect(self.save)
        self.wake_words.editingFinished.connect(self.save)
        self.tail_delay_spin.valueChanged.connect(lambda _v: self.save())

    def refresh(self):
        """从配置填充控件。"""
        self._loading = True
        try:
            c = self.cfg
            self.voice_chk.setChecked(c.voice_feedback)
            self.mic_chk.setChecked(c.input_source == "mic")
            # 「手机」「网络」同为 phone 源：按 phone_via 还原勾的是哪个入口（2026-12-31）
            _via_phone = c.input_source == "phone" and getattr(c, "phone_via", "net") == "phone"
            self.mobile_chk.setChecked(_via_phone)
            self.phone_chk.setChecked(c.input_source == "phone" and not _via_phone)
            self.vp_chk.setChecked(c.voiceprint_enabled)
            self.sub_chk.setChecked(c.subtitle_enabled)
            self.bilingual_chk.setChecked(c.bilingual)
            _cur = c.asr_model or paths.default_asr_model()
            _idx = self.asr_combo.findData(_cur)
            if _idx >= 0:
                self.asr_combo.setCurrentIndex(_idx)
            self.acc_combo.setCurrentIndex(1 if c.asr_accurate else 0)
            self.semantic_chk.setChecked(c.semantic_enabled)
            self.punct_chk.setChecked(c.punct_enabled)
            self.whitelist_chk.setChecked(c.whitelist_enabled)
            self.whitelist_tone_chk.setChecked(c.whitelist_tone_match)
            self.hotkey_toggle.setText(", ".join(getattr(c, "hotkey_toggles", None) or [c.hotkey_toggle]))
            self.wake_words.setText(" ".join(c.wake_words))
            self.enable_kws.setChecked(c.enable_kws)
            self.inject_enter.setChecked(c.inject_enter_on_finish)
            self.live_out.setChecked(c.live_inject_ui)
            self.autostart_chk.setChecked(bool(getattr(c, "autostart", False)))
            self.lang_chk.setChecked(i18n.language() == "en")
            self.tail_delay_spin.setValue(float(c.tail_silence_seconds))
        finally:
            self._loading = False
        self._update_vp_status()

    def _on_vp_toggled(self, checked):
        """勾选「声纹识别」时，若从未注册过声纹 → 弹出注册窗口引导注册。

        仅响应用户交互（_loading 时是 refresh() 程序填充，不弹）。
        """
        if self._loading or not checked:
            return
        try:
            from .. import speaker as spk
            if not spk.SpeakerVerifier.get().is_registered():
                self._open_voiceprint_register()
        except Exception:
            pass   # 未注册判断失败时不阻断，保持勾选

    def _open_voiceprint_register(self):
        """弹出声纹注册窗口（模态）；关闭后刷新注册状态标记。"""
        from .voiceprint_dialog import VoicePrintDialog
        dlg = VoicePrintDialog(self.cfg, self)
        dlg.exec()
        self._update_vp_status()

    def _update_vp_status(self):
        """更新声纹注册状态标记：已注册 ✓，未注册 ✗（白色，黑底下清晰）。"""
        try:
            from .. import speaker as spk
            reg = spk.SpeakerVerifier.get().is_registered()
        except Exception:
            reg = False
        self.vp_status.setText("✓" if reg else "✗")
        self.vp_status.setStyleSheet(
            "color:#ffffff; font-weight:bold; font-size:15px;")
        self.vp_status.setToolTip(tr("已注册声纹") if reg else tr("未注册声纹（请到 文件→声纹注册）"))

    @staticmethod
    def _parse_keys(text: str):
        """把设置框文本解析为快捷键列表（逗号/空格分隔，去空去重保序）。

        例："F2, F3,F4" → ["F2","F3","F4"]；空/非法 → ["F3"]。
        """
        out, seen = [], set()
        for tok in str(text or "").replace("，", ",").split():
            k = tok.strip().rstrip(",").strip()
            if k and k.lower() not in seen:
                seen.add(k.lower())
                out.append(k)
        return out or ["F3"]

    def save(self):
        """写回配置并保存；模型/精度变化时即时重载 ASR。

        自动保存（2026-11-23 起）：由控件信号直接触发，不再需要点按钮。
        - `_loading`（refresh 程序填充控件）时不响应，避免启动即写盘；
        - 副作用（唤醒词/输入源/字幕/模型）只在对应设置真正变化时执行，
          防止高频触发反复重建 KWS/ASR。
        """
        if self._loading:
            return
        from dataclasses import asdict
        c = self.cfg
        old = asdict(c)          # 赋值前快照，用于判断"是否真有变化"
        old_model = c.asr_model or paths.default_asr_model()
        old_acc = c.asr_accurate
        old_bilingual = c.bilingual
        old_hotkey = tuple(k.lower() for k in (getattr(c, "hotkey_toggles", None) or [c.hotkey_toggle]))
        # 输入源主开关：本机mic / 手机 / 网络 三选一（ESP32 已从 UI 移除，2026-12-29）。
        # 「手机」「网络」底层同为 input_source="phone"，phone_via 记录勾的入口（2026-12-31）
        if self.mobile_chk.isChecked():
            c.input_source = "phone"
            c.phone_via = "phone"
        elif self.phone_chk.isChecked():
            c.input_source = "phone"
            c.phone_via = "net"
        else:
            c.input_source = "mic"
        c.voice_feedback = self.voice_chk.isChecked()
        c.voiceprint_enabled = self.vp_chk.isChecked()
        c.subtitle_enabled = self.sub_chk.isChecked()
        c.bilingual = self.bilingual_chk.isChecked()
        c.asr_model = self.asr_combo.currentData()
        c.asr_accurate = self.acc_combo.currentData()
        c.semantic_enabled = self.semantic_chk.isChecked()
        c.punct_enabled = self.punct_chk.isChecked()
        c.whitelist_enabled = self.whitelist_chk.isChecked()
        c.whitelist_tone_match = self.whitelist_tone_chk.isChecked()
        keys = self._parse_keys(self.hotkey_toggle.text())
        c.hotkey_toggles = keys
        c.hotkey_toggle = keys[0]   # 兼容旧单键字段（多键以列表为准）
        c.wake_words = [w for w in self.wake_words.text().split() if w] or ["我说"]
        c.enable_kws = self.enable_kws.isChecked()
        c.inject_enter_on_finish = self.inject_enter.isChecked()
        c.live_inject_ui = self.live_out.isChecked()
        c.autostart = self.autostart_chk.isChecked()
        c.ui_lang = "en" if self.lang_chk.isChecked() else "zh"
        # 内部引擎开关恒为默认 True（不暴露给 UI）。2026-12-03：配置文件里
        # 残留的 live_inject=false 会让「流式输出」复选框勾了也不生效（引擎
        # 条件是 live_inject and live_inject_ui），保存设置时一并复位。
        c.live_inject = True
        # 语音结束后延时秒数（finish 补的尾静音），clamp 到 2.0~6.0，失败回退 3.0
        try:
            c.tail_silence_seconds = max(2.0, min(6.0, float(self.tail_delay_spin.value())))
        except Exception:
            c.tail_silence_seconds = 3.0
        c.save()
        # 双语界面（2027-01-01）：切换「英文界面」复选框 → 立即设定语言并通知宿主重建界面
        # （MainWindow 收到 language_changed 后重建表单/菜单/标题，无需重启程序）。
        # 信号用 singleShot(0) 延迟到本次 save() 返回后再发：避免在 save() 执行中途销毁自身。
        _lang_changed = False
        if c.ui_lang != (old.get("ui_lang") or ""):
            _prev_lang = i18n.language()
            i18n.set_language(c.ui_lang)
            if i18n.language() != _prev_lang:
                _lang_changed = True
        # 开机启动（2026-12-21）：勾选状态变化 → 立即写/删 HKCU Run 启动项。
        # 写失败时回滚勾选框与配置并弹窗，保证 勾选框 = 配置 = 注册表 三者一致。
        if c.autostart != old.get("autostart"):
            try:
                from .. import autostart as _autostart
                _ok, _msg = _autostart.set_enabled(bool(c.autostart))
            except Exception as _e:
                _ok, _msg = False, str(_e)
            print(f"[settings] 开机启动={'开' if c.autostart else '关'} -> "
                  f"{'OK' if _ok else 'FAIL ' + _msg}")
            if not _ok:
                c.autostart = bool(old.get("autostart", False))
                c.save()
                self._loading = True
                try:
                    self.autostart_chk.setChecked(c.autostart)
                finally:
                    self._loading = False
                QMessageBox.warning(self, tr("开机启动"), tr("设置开机启动失败：%s") % _msg)
        # 激活快捷键变化 → 立即重新挂钩子（否则新旧键同时失效，2026-11-28）
        new_hotkey = tuple(k.lower() for k in c.hotkey_toggles)
        if old_hotkey != new_hotkey:
            try:
                hk = getattr(self.engine, "hotkey_manager", None)
                if hk is not None:
                    hk.reregister()
                    print(f"[settings] 快捷键改为 {', '.join(c.hotkey_toggles)}，已重新注册")
            except Exception as e:
                print(f"[settings] 快捷键重新注册失败: {e}")
        # 2026-12-02 修复：原条件写成 `!= old: return`（有变化反而 return），
        # 导致所有即时生效副作用（唤醒词/输入源/字幕/白名单）从不执行——
        # 勾选「字幕」后 apply_subtitle 永不调用，字幕浮窗从不显示。
        # 正确语义：无实际变化（信号重复触发）→ 不做副作用。
        if _lang_changed:
            # 界面语言切换：延迟到 save() 返回后通知宿主重建界面（立即刷新，无需重启）
            QTimer.singleShot(0, self.language_changed.emit)
        if asdict(c) == old:
            return
        # 唤醒词即时生效：同步模型 keywords.txt + 重建 KWS spotter（用户自行设定）
        if c.wake_words != old.get("wake_words"):
            try:
                _ok, _unsup = self.engine.set_wake_words(c.wake_words)
                if _unsup:
                    QMessageBox.warning(self, tr("部分唤醒词模型不支持"),
                        tr("以下唤醒词模型暂不支持（已保存但不生效）：") + "、".join(_unsup)
                        + tr("\n\n可用：我说 / isay / 喵喵（可在输入框选一个或自己输入）。"))
            except Exception:
                pass
        # 音频输入源即时生效（本机mic / 网络 二选一）
        if c.input_source != old.get("input_source"):
            try:
                self.engine.set_input_source(c.input_source)
            except Exception:
                pass
        # 字幕开关即时生效（显示/隐藏字幕浮窗）
        if c.subtitle_enabled != old.get("subtitle_enabled"):
            try:
                self.engine.apply_subtitle()
            except Exception:
                pass
        # 同音字白名单：声调一致 / 候选取舍规则即时生效
        if (c.whitelist_enabled != old.get("whitelist_enabled")
                or c.whitelist_tone_match != old.get("whitelist_tone_match")):
            try:
                self.engine.apply_whitelist_settings()
            except Exception:
                pass
        # 模型/精度/中英混合变化 → 空闲时即时重载 ASR
        if (c.asr_model != old_model or c.asr_accurate != old_acc
                or c.bilingual != old_bilingual):
            ok, msg = self.engine.set_asr_model(c.asr_model, c.asr_accurate)
            if not ok:
                QMessageBox.warning(self, tr("模型切换失败"), msg)
        # 按需下载（2027-01-01）：本次新启用的功能/切换的模型若本地缺失，提示立即下载
        try:
            self._ensure_feature_models(c, old)
        except Exception as _e:
            print(f"[settings] 模型检查失败: {_e}")

    def _ensure_feature_models(self, c, old):
        """设置变更后：新启用功能/切换的模型缺失时询问是否立即下载；不下载则记入跳过。"""
        from types import SimpleNamespace
        from .. import model_manager
        from .model_download_dialog import download_models_interactive
        try:
            old_keys = {s.key for s in model_manager.required_specs(SimpleNamespace(**old))}
        except Exception:
            old_keys = set()
        new_req = model_manager.required_specs(c)
        skipped = set(getattr(c, "models_skipped", None) or [])
        need = [s for s in new_req
                if not model_manager.is_present(s)
                and (s.key not in old_keys or s.key not in skipped)]
        if not need:
            return
        names = "\n".join("  · " + tr(s.title) for s in need)
        total = sum(s.approx_mb for s in need)
        ret = QMessageBox.question(
            self, tr("下载模型"),
            tr("以下已启用的功能需要下载模型：\n%s\n\n约 %d MB，是否现在从模型服务器下载？")
            % (names, total),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if ret == QMessageBox.Yes and download_models_interactive(need, c, self, allow_skip=True):
            c.models_skipped = sorted(skipped - {s.key for s in need})
            c.save()
            try:
                self.engine.set_asr_model(c.asr_model, c.asr_accurate)
            except Exception:
                pass
        else:
            c.models_skipped = sorted(skipped | {s.key for s in need})
            c.save()
            if ret == QMessageBox.No:
                QMessageBox.information(
                    self, tr("下载模型"),
                    tr("已暂不下载；相关功能需在「文件 → 模型下载」中下载模型后生效。"))

    def _open_whitelist(self):
        """打开同音字白名单管理窗口（加入/删除/导入/导出，改动即时生效）。"""
        try:
            from .whitelist_dialog import WhitelistDialog
            dlg = WhitelistDialog(self.cfg, self)
            # 词表是同一个单例，窗口里的增删即时生效，无需重启/重载
            dlg.exec()
        except Exception as e:
            QMessageBox.warning(self, tr("同音字白名单"), tr("打开失败：%s") % e)

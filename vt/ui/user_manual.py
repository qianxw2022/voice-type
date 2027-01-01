# -*- coding: utf-8 -*-
"""使用手册（富文本）：帮助菜单 → 弹出深色富文本手册窗口。

实现要点：
  - 左侧「目录」列表 + 右侧 QTextBrowser（HTML 富文本：标题/表格/提示框/按键块）；
  - 点击目录 → 用章节标题文本在文档里定位并滚动（PySide6 的 QTextDocument
    不暴露 anchors/findBlockByObjectName，故用 document.find() 文本定位，
    章节标题与目录条目一一对应、全文唯一）。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QListWidget, QTextBrowser,
    QPushButton, QLabel,
)

from ..i18n import tr
from ..version import APP_VERSION

# 深色主题（与主界面 #1e1e1e 背景协调）
_QSS = """
    QDialog { background:#1e1e1e; }
    QTextBrowser { background:#1e1e1e; color:#e6e6e6; border:1px solid #444;
                   padding:10px; font-size:14px; }
    QListWidget { background:#171717; color:#e6e6e6; border:1px solid #444;
                  font-size:14px; }
    QListWidget::item { padding:6px 10px; }
    QListWidget::item:selected { background:#2d5a9e; color:#ffffff; }
    QLabel { color:#bbbbbb; }
    QPushButton { background:#333333; color:#ffffff; border:1px solid #555555;
                 border-radius:4px; padding:5px 14px; }
    QPushButton:hover { background:#444444; }
"""

# 正文 CSS 片段（Qt 只支持行内样式 + 少量属性，避免 {} 选择器）
_CSS_H1 = ("font-size:20px; font-weight:bold; color:#ffffff; "
           "background-color:#2b2b2b; padding:6px 8px;")
_CSS_H2 = ("font-size:16px; font-weight:bold; color:#8ab4f8; "
           "background-color:#252525; padding:5px 8px; margin-top:12px;")
_CSS_TBL = ("border:1px solid #555555; border-collapse:collapse; "
            "color:#e6e6e6;")
_CSS_TH = ("border:1px solid #555555; background-color:#333333; color:#ffffff; "
           "padding:4px 8px;")
_CSS_TD = ("border:1px solid #555555; padding:4px 8px; color:#e6e6e6;")
_CSS_KBD = ("background-color:#3a3a3a; color:#ffffff; border:1px solid #666; "
            "border-radius:3px; padding:0 5px; font-family:Consolas;")
_CSS_TIP = ("background-color:#233043; border-left:3px solid #4a9eff; "
           "padding:6px 8px; color:#d8e6f7;")
_CSS_WARN = ("background-color:#3a2f22; border-left:3px solid #e8a33d; "
            "padding:6px 8px; color:#f0e2c8;")
_CSS_OK = ("background-color:#22332a; border-left:3px solid #4caf7d; "
           "padding:6px 8px; color:#d6efe2;")


def _h1(t):
    return f'<p style="{_CSS_H1}">{t}</p>'


def _h2(t):
    return f'<p style="{_CSS_H2}">{t}</p>'


def _p(t):
    return f'<p style="color:#e6e6e6;">{t}</p>'


def _li(t):
    return f'<li style="color:#e6e6e6;">{t}</li>'


def _ul(items):
    return "<ul>" + "".join(_li(x) for x in items) + "</ul>"


def _kbd(t):
    return f'<span style="{_CSS_KBD}">{t}</span>'


def _tip(t):
    return f'<p style="{_CSS_TIP}">ℹ {t}</p>'


def _warn(t):
    return f'<p style="{_CSS_WARN}">⚠ {t}</p>'


def _ok(t):
    return f'<p style="{_CSS_OK}">✓ {t}</p>'


def _table(head, rows):
    out = ['<table cellspacing="0" cellpadding="0" style="%s">' % _CSS_TBL,
           "<tr>"]
    out += ["<th style='%s'>%s</th>" % (_CSS_TH, h) for h in head]
    out.append("</tr>")
    for r in rows:
        out.append("<tr>")
        out += ["<td style='%s'>%s</td>" % (_CSS_TD, c) for c in r]
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)


def build_sections():
    """返回 [(章节 id, 目录标题, HTML 正文), ...]。"""
    secs = []

    def _s(t):
        return tr(t)

    secs.append(("quick", _s("1. 快速上手"), _h1(_s("1. 快速上手")) + _ul([
        _s("程序常驻后台：开机自启，任务栏/浮窗上有一个话筒图标，双击可打开本界面。"),
        _s("按 %s（默认 F3）开始/再次按下停止听写；文字自动输入到当前光标所在的输入框。")
        % _kbd(_s("激活快捷键")),
        _s("说唤醒词「我说」+ 内容，可不用按键直接开始（勾选「启用语音唤醒」后生效）。"),
        _s("先点一下要输入文字的窗口（输入框/聊天框），保证焦点在它上面，再开始说。"),
    ]) + _tip(_s("最简单的用法：点一下输入框 → 按 F3 → 说话 → 再按 F3（或说完停顿自动结束）。"))))

    secs.append(("source", _s("2. 输入源"), _h1(_s("2. 输入源")) + _ul([
        _s("第一排互斥勾选：本机mic / 手机 / 网络 三选一，勾一个自动取消另两个。"),
        _s("本机mic：直接用电脑的麦克风。"),
        _s("手机：勾选后输入音源从手机来——手机连上后说话，文字注入本机（手机经网络 WS 推流）。"),
        _s("网络：接收网络音频流（WebSocket 端口 8090）注入文字，本机不采集麦克风。"),
        _s("适合远程/异地语音输入：别的电脑把音频经 WS 推过来，本机识别后注入当前输入框；新机器只需装好本程序并勾选此项即可当接收端。"),
    ]) + _p(_s("连手机：")) + _ul([
        _s("点界面上的「手机端安装」按钮（或 文件 → 手机扫码安装）→ 手机扫二维码下载 APK。"),
        _s("装好后手机与电脑在同一局域网，勾选「手机」即可用声音输入（「手机」与「网络」同为一路音源，勾哪个都行）。"),
    ]) + _warn(_s("多个源同时采集会互相打架，程序已做互斥；若发现识别混乱，请只保留一个。"))))

    secs.append(("model", _s("3. 识别设置"), _h1(_s("3. 识别设置")) + _ul([
        _s("语音识别模型：大 / 小。大模型更准，小模型更快、更省资源。"),
        _s("精度：int8（快）/ fp32（准）。机器不卡就先选 int8。"),
        _s("语义指令：识别「发送/删除/换行/回车/取消」这类口语指令并自动执行。"),
        _s("标点恢复：自动补逗号、句号、问号。"),
        _s("语音播报：识别结果用电脑声音读一遍（方便确认）。"),
        _s("同音字白名单：识别出同音字时优先用白名单里的写法（见下节）。"),
    ]) + _tip(_s("追求准确率：大模型 + fp32；追求速度：小模型 + int8。"))
            + _h1(_s("3.1 同音字白名单")) + _ul([
        _s("同音字是所有语音输入法的通病（「重新」→「冲薪」、「在」→「再」）。"),
        _s("把常写错的词加进白名单：入口在设置里的「同音字白名单」组，或 文件 → 同音字白名单。"),
        _s("词表是**活的**：可随时加入 / 删除 / 批量导入 / 导出，改动立即生效。"),
        _s("规则：同音优先，长词优先；同长度后加入的优先（如 在/再 都在表里时取后加的那个）。"),
        _s("词表存在用户数据目录 vt_whitelist.json，重装软件/系统都保留，也能用记事本直接编辑。"),
    ]) + _warn(_s("别把「在/再、的/地」这类常用虚词加进白名单——那是全局强制替换，"
                  "会把本来正确的也改错。白名单适合专有名词和专业术语。"))))

    secs.append(("mixed", _s("4. 中英混合输入"), _h1(_s("4. 中英混合输入")) + _ul([
        _s("勾选「双语」后启用中英双语模型，能识别中文里夹的英文/数字；不勾只识中文。"),
        _s("英文、数字会自动去掉与中文之间的空格，直接紧贴（如「到over时」「这个max9814很好」）。"),
        _s("英文单词之间、英文与数字之间的空格**保留**（如 hello world、note 14）。"),
        _s("全角英文自动转半角小写（如 Ｍａｘ → max）。"),
        _s("逐个念字母数字（m a x 九八幺四）会自动拼成代码 max9814。"),
    ]) + _table([_s("你念的"), _s("输入出来的")], [
        [_s("这个 max9814 很好"), _s("这个max9814很好")],
        [_s("到 over 时"), _s("到over时")],
        ["note 14", _s("note 14（英文与数字间空格保留）")],
        [_s("m a x 九八幺四"), "max9814"],
    ]) + ""))

    secs.append(("hotkey", _s("5. 快捷键与唤醒"), _h1(_s("5. 快捷键与唤醒")) + _ul([
        _s("激活快捷键：默认 F3，可按成别的键（如 F9、Ctrl+Alt+Space）。"),
        _s("唤醒词：默认「我说」，可改任意中文词（空格分隔可多个）。"),
        _s("「启用语音唤醒」勾选后，说唤醒词即开始听写，不用按键。"),
        _s("语音结束后延时：说完后补多少秒静音再结束识别。"),
    ]) + _table([_s("延时"), _s("效果")], [
        [_s("3.0 秒（默认）"), _s("最稳，末尾字基本不会丢")],
        [_s("2.5 秒"), _s("更快，尾字仍完整，推荐")],
        [_s("2.0 秒"), _s("最快档，个别短句末尾字可能丢")],
    ]) + _warn(_s("实测低于 2.5 秒会丢末尾字（如「请试试这个」只剩「请试试」），"
                 "所以这里下限设为 2.0 秒。"))))

    secs.append(("out", _s("6. 输出选项"), _h1(_s("6. 输出选项")) + _ul([
        _s("流式输出：勾选后边说边把文字实时打进目标程序；不勾则说完一次性注入。"),
        _s("听写结束自动回车：识别结束后自动按一次回车。"),
        _s("字幕：勾选后在屏幕上叠加显示实时识别文字（字幕设置可改字体/字号/颜色）。"),
    ]) + _tip(_s("打长文建议开「流式输出」，看得到实时结果，错了也能马上按停止。"))))

    secs.append(("vp", _s("7. 声纹识别"), _h1(_s("7. 声纹识别")) + _ul([
        _s("勾选「声纹识别」后，程序会在开始听写前先录 3 秒声音验证是不是你本人。"),
        _s("从未注册过就勾选 → 自动弹出「声纹注册」窗口，照着朗读 3 段即可完成注册。"),
        _s("已注册 → 勾选直接启用（不弹窗），状态标记显示 ✓。"),
        _s("文件 → 声纹注册：已注册时会先弹确认框，点「是」才重新注册并覆盖旧声纹；"
           "点「否」保留原来的。"),
    ]) + _ok(_s("声纹数据保存在用户数据目录的 vt_speaker.json，重装软件不会丢。"))))

    secs.append(("faq", _s("8. 常见问题"), _h1(_s("8. 常见问题")) + _ul([
        _s("<b>末尾字丢了</b>：把「语音结束后延时」调到 2.5~3.0 秒。"),
        _s("<b>快捷键没反应</b>：换一个不冲突的键（F3 常被其他软件占用）；"
           "程序必须在后台运行（浮窗存在）。"),
        _s("<b>识别不准</b>：换「大模型 + fp32」，中英混合记得勾「双语」。"),
        _s("<b>有杂音/环境吵</b>：用「网络」（手机/远程麦离嘴近）一些，或换个安静位置。"),
        _s("<b>升级版本</b>：点界面下方的「强制更新」按钮，自动检查→下载→安装→重启。"),
        _s("<b>卸载不干净</b>：卸载后若还有残留注册表/目录，可用清理工具清一遍。"),
    ]) + ""))

    secs.append(("data", _s("9. 数据与文件位置"), _h1(_s("9. 数据与文件位置")) + _ul([
        _s("程序与模型：安装目录（如 D:\\VoiceType）及其 models\\ 子目录。"),
        _s("用户数据：安装目录**同级**的 VoiceType_Data 目录（如 D:\\VoiceType_Data），"
           "里面是配置 vt_config.json、声纹 vt_speaker.json、日志 logs\\。"),
        _s("重装软件只覆盖安装目录，**不会**删数据；重装系统（C 盘重装）若程序装在 D 盘，数据也在 D 盘 → 保留。"),
    ]) + _tip(_s("建议把程序装到非系统盘（如 D 盘），这样重装系统也不丢配置和声纹。"))))

    return secs


class UserManualDialog(QDialog):
    """使用手册窗口：左侧目录 + 右侧富文本正文。"""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self._secs = build_sections()

        self.setWindowTitle(tr("使用手册 · VT 语音输入法"))
        self.setMinimumSize(760, 560)
        self.resize(900, 640)
        self.setStyleSheet(_QSS)
        self._build()

    def _build(self):
        lay = QHBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(10, 10, 10, 10)

        # ---- 左：标题 + 目录 ----
        left = QVBoxLayout()
        left.setSpacing(8)
        self.title_lbl = QLabel(
            f"<b style='font-size:16px;'>{tr('VT 语音输入法')}</b><br>"
            f"<span style='color:#888;'>{tr('版本 %s · 使用手册') % APP_VERSION}</span>")
        self.title_lbl.setWordWrap(True)
        left.addWidget(self.title_lbl)

        left.addWidget(QLabel(tr("<b>目录</b>")))
        self.nav = QListWidget()
        for key, title, _ in self._secs:
            self.nav.addItem(f"{title}")
        self.nav.currentRowChanged.connect(self._on_nav)
        left.addWidget(self.nav, 1)

        back_btn = QPushButton(tr("显示全部"))
        back_btn.clicked.connect(self._show_all)
        left.addWidget(back_btn)

        right = QVBoxLayout()
        right.setSpacing(6)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(True)
        self.browser.setOpenExternalLinks(False)
        right.addWidget(self.browser, 1)
        close_btn = QPushButton(tr("关闭"))
        close_btn.clicked.connect(self.accept)
        right.addWidget(close_btn, 0, Qt.AlignRight)

        lay.addLayout(left, 1)
        lay.addLayout(right, 3)

        self._render_all()
        self.nav.setCurrentRow(0)

    def _doc_html(self):
        """整篇手册 HTML（正文 = 各章节顺序拼接；定位用章节标题文本）。"""
        return (
            '<!DOCTYPE html><html><body>'
            '<div style="font-family:\'Microsoft YaHei UI\',sans-serif;">'
            + "".join(h for _, _, h in self._secs)
            + '</div></body></html>')

    def _render_all(self):
        """渲染整篇手册：顶部标题（含当前快捷键/唤醒词）+ 各章节。"""
        hot = " / ".join(_kbd(k) for k in (getattr(self.cfg, "hotkey_toggles", None) or [self.cfg.hotkey_toggle]))
        wake = " / ".join(self.cfg.wake_words)
        head = _h1(tr("使用手册")) + _p(
            tr("版本 %s ｜ 激活快捷键 %s ｜ 唤醒词 %s") % (APP_VERSION, hot, wake)) + _p(
            tr("左侧目录可快速跳转到任意章节。"))
        self.browser.setHtml(head + "".join(h for _, _, h in self._secs))

    def _goto(self, key):
        """跳到指定章节：用章节标题文本在文档里定位（PySide6 的 QTextDocument
        不暴露 anchors/findBlockByObjectName，故用 document.find 文本定位）。"""
        idx = next((i for i, s in enumerate(self._secs) if s[0] == key), -1)
        if idx < 0:
            return
        cur = self.browser.document().find(self._secs[idx][1])
        if cur.hasSelection():
            self.browser.setTextCursor(cur)
            self.browser.ensureCursorVisible()

    def _on_nav(self, row):
        if 0 <= row < len(self._secs):
            self._goto(self._secs[row][0])

    def _show_all(self):
        self._render_all()
        self.browser.verticalScrollBar().setValue(0)
# -*- coding: utf-8 -*-
"""核心编排：状态机 + 音频路由 + 激活/听写/注入。

状态：
  IDLE       —— 空闲，KWS 常驻监听唤醒词
  LISTENING  —— 听写中，音频喂给流式 ASR，实时字幕

线程模型（关键：sherpa-onnx 对象只在 AudioWorker 线程访问，无竞争）：
  - PortAudio 回调线程：采集音频，仅入队（轻量）
  - AudioWorker 线程：取音频块，按 state 路由到 ASR/KWS，并 decode
  - Qt 主线程：UI + 状态切换（toggle）+ overlay
"""
import queue
import re
import threading
import time

import numpy as np

from PySide6.QtCore import QObject, Signal

from . import asr, kws, audio, inject, esp32
from . import speaker as spk
from . import wake_match
from .config import Config
from .overlay import OverlayWindow, SubtitleWindow

STATE_IDLE = "idle"
STATE_LISTENING = "listening"


def collapse_repeats(text: str):
    """折叠 ASR 流式模型的病理性重复/幻觉，同时保留中文合法叠词。

    背景：流式 ASR（sherpa-onnx zipformer，尤其 int8/双语模型）在不确定时会把
    同一假设反复吐出（"测试测试""目前目前目前""这仍然是这仍然是"）。实时增量
    注入忠实复现后无法回滚 → 用户口述一遍却打出大量重复词；非实时只有 final
    结果，所以症状轻。

    2026-11-22 修复：旧实现用"步进 L 切分 + 首处命中即 break"，存在两个缺陷——
    ① 只折叠第一个发现的重复（"测试测试修改后的修改后的输入法" 折叠掉开头
    "测试测试" 后 break，漏掉后面的 "修改后的修改后的"）；
    ② 扫描只对齐 L 的整数倍位置（i += L），非对齐的重复永远扫不到。
    新实现改为正则滑动窗口：对每个单元长 L，从任意位置检测连续重复并折叠，
    循环到稳定，保证所有位置的重复都被折叠（"ABABAB"→"AB" 而非 "ABAB"）。

    分级阈值（兼顾合法叠词，避免误伤正常语料）：
    - 单元长 1（单字叠）：连续 >=3 次才折叠 → 保留"谢谢/看看/妈妈/高高兴兴"，
      折叠"问题题题"这类单字抖动。
    - 单元长 >=2：连续 >=2 次即折叠 → 覆盖"测试测试""目前目前""重大重大"
      "这仍然是这仍然是"及长句重复等用户报告的主要病理形式。
    """
    if not text:
        return text
    prev = None
    while prev != text:
        prev = text
        n = len(text)
        # 从短单元向长单元扫描，保证 "ABABAB" 折成 "AB" 而非 "ABAB"。
        for L in range(1, n // 2 + 1):
            need = 3 if L == 1 else 2   # 单字叠保留 2 次，多字片段 2 连即折叠
            # chunk 出现 >= need 次 → 折叠成 1 次（\1{need-1,} 表示其后至少 need-1 次重复）。
            # 正则引擎在任意位置滑动匹配，天然覆盖非对齐重复，且一次 sub 折叠所有出现位置。
            pat = re.compile(r'(.{%d})\1{%d,}' % (L, need - 1))
            new = pat.sub(r'\1', text)
            if new != text:
                text = new
                break   # 折叠后重新扫描（可能产生新的更短重复）
    return text


def strip_hallucinated_tail(text: str):
    """删除句尾孤立拉丁字母（双语 ASR 在弱信号下的句尾幻觉，如 '的v'/'原因的 V'）。

    关键修正（2026-11-22）：标点恢复（punct.add）会在 final 末尾加"。"，
    若幻觉字母后面紧跟"。"，旧正则（汉字后单个字母 + 尾部空白）因句号不是空白
    而匹配不到，导致"…的 V。" 的 V 漏网被注入（用户看到句尾 v + 输入法 V 模式弹窗）。
    新正则允许字母后跟任意尾部标点/空白，把"字母+其后的标点"一并删掉。

    规则：
    1) 整段是纯拉丁字母+空白且 ≤2 字符（如 "v"、"V"、" v"）→ 视为整段幻觉，清空；
    2) 汉字 [+空格] + 单个拉丁字母 + [尾部标点/空白到末尾] → 删（标点也删，
       因为标点是加在幻觉字母之后的）。循环处理可能连续多个幻觉字母。
    不会误删正常英文词（"Apple" 结尾的 e 前是拉丁 l，不满足"汉字前置"条件；
    "hello"、"CRV"、"OVER"、"SERVER" 同理；多字母英文词 [a-zA-Z] 只匹配单个，
    其后的字母不在标点类里，无法命中 $ 锚点）。
    """
    if not text:
        return text
    # 1) 整段纯拉丁+空白且很短 → 幻觉（弱麦句尾吐单个 v/A/C 且无正文）
    if re.fullmatch(r'[a-zA-Z\s\u3000]{1,2}', text):
        return ""
    # 2) 汉字前置 + 单个拉丁字母 + 尾部标点/空白 → 删字母及其后标点
    while True:
        new = re.sub(
            r'([\u4e00-\u9fff])\s*[a-zA-Z]'
            r'[\s\u3000\u3002\uff0c\uff01\uff1f\uff1b\uff1a\u3001,.!?;:]*$',
            r'\1', text)
        if new == text:
            break
        text = new.rstrip()
    return text


class VoiceEngine(QObject):
    partial_text = Signal(str)       # 实时字幕（部分结果）
    state_changed = Signal(str)      # idle / listening
    final_text = Signal(str)         # 听写结束最终文本（已注入）
    wake_detected = Signal(str)      # 唤醒词（后台线程发出）
    error = Signal(str)
    # 跨线程切换请求：任何线程调用 request_toggle() -> 主线程 toggle
    _toggle_req = Signal()
    # 端点(停顿)自动结束听写：worker 线程发出 -> 主线程 _stop_listening
    _auto_stop_req = Signal()
    # 实时增量注入：worker 线程发出部分结果 -> 主线程 _on_live_inject（增量注入）
    _live_inject_req = Signal(str)
    # 声纹验证完成（worker 线程验证后发结果）-> 主线程决定是否丢弃本次听写。
    # 2026-11-24 并行方案：听写与验证同时进行（音频既喂 ASR 又喂验证缓冲），
    # 验证不通过才丢弃；不再需要把验证音频单独喂回（已并行喂过 ASR）。
    _verify_done = Signal(bool)

    # 手机端「空格」按钮：ws 线程发出 → 主线程注入（跨线程必须走信号）
    _manual_space_req = Signal()
    # 手机端 start/stop：ws 线程只 emit，主线程按状态切换。
    # 绝不能在 ws 线程直接 toggle()——toggle 内含 inject/剪贴板等可能永久阻塞的
    # 调用，一旦卡住会拖死 WS event loop，导致所有新连接握手超时（实测踩过）。
    _listen_req = Signal(bool)
    _asr_rebuilt = Signal(object)   # 模型后台加载完成（跨线程回主线程替换 _asr）

    def __init__(self, cfg: Config):
        super().__init__()
        self.cfg = cfg
        self.state = STATE_IDLE
        self._asr = None
        self._kws = None
        self._mic = None
        self._esp32 = None  # ESP32 无线麦（阶段 D：input_source=="esp32" 时创建）
        # 环境噪音谱减降噪（2026-12-16 任务书：采样环境噪音 3s + 谱减降噪）
        self._noise_profile = None      # 懒加载的噪音频谱（load_profile 缓存）
        self._noise_stream = None       # DenoiseStream 实例（降噪开启且已采样时建）
        self._sampling = False          # 采样环境噪音标志（采集线程置，采样期间旁路入队）
        self._sample_buf = []           # 采样原始块累积（坏样本过滤后，不经降噪）
        self._sample_len = 0            # 已采样样本数
        self._sample_target = 0         # 目标样本数（seconds*sample_rate）
        # ASR 唤醒检测：空闲时用 ASR 识别 + 拼音匹配用户自定义唤醒词
        # （KWS 模型只对"我说"真实人声可靠，自定义词需走 ASR，见 wake_match）
        self._wake_stream = None
        self._wake_utbuf = []           # 2027-01-01 诊断：空闲期唤醒音频缓冲（句子结束转储）
        self._wake_ut_n = 0
        self._wake_trail_s = 0.0        # 2027-01-01 修复：fresh 话语后的尾部静音喂流时长
        self._wake_grace_until = 0.0    # 2027-01-01 修复：唤醒后宽限期截止时刻（此期间忽略停顿自动结束）
        self._wake_grace_logged = False  # 宽限期忽略日志只打一次
        self._wake_words = list(cfg.wake_words)
        # 唤醒静音门控（2026-12-31）：防止背景音频（旁侧手机播放视频等）被
        # ASR 唤醒识别误触发。只有"≥WAKE_MIN_SILENCE_SECONDS 静音后紧跟的话语"
        # 才允许命中唤醒词——真正唤醒词是从安静开始说出的独立语句；连续播放的
        # 背景音频没有静音间隙，不会误触发听写。
        self._wake_silence_s = 0.0          # 空闲期连续静音时长（worker 线程）
        self._wake_silence_ok = False       # 已积累足够静音（≥门限），下一段话语可视为新鲜
        self._wake_was_silent = True        # 上一块是否静音（用于识别话语起始）
        self._wake_utterance_fresh = False  # 当前话语是否紧跟足够静音（新鲜语句才可命中）
        self.overlay = OverlayWindow(cfg)
        self.subtitle = SubtitleWindow(cfg, self.overlay)   # 字幕浮窗（兔头上方一行）
        self._toggle_req.connect(self.toggle)
        # 端点(停顿)自动结束听写并注入：由 worker 线程发出，主线程执行。
        # 按住说话期间忽略（_hold_listen），避免停顿自动结束→IDLE→on_press 自动重复→重复注入。
        self._auto_stop_req.connect(self._on_auto_stop)
        # 实时增量注入：worker 线程发出部分结果 -> 主线程 _on_live_inject
        self._live_inject_req.connect(self._on_live_inject)
        # 声纹验证：听写前说话人验证（开启+已注册时）
        self._verify_done.connect(self._on_verify_done)
        self._manual_space_req.connect(self._on_manual_space)
        self._listen_req.connect(self._on_listen_req)
        self._asr_rebuilt.connect(self._on_asr_rebuilt)   # 模型后台加载完成回主线程替换
        self._verifying = False        # 声纹验证中（worker 线程收集缓冲）
        self._verify_buf = []          # 验证音频缓冲（float32 块）
        self._verify_s = 0.0           # 已验证时长（秒）
        self._live_injected = ""   # 已增量注入的文本（防止结束时重复注入）
        # 跨次听写回退：记录上次实际注入的文本和目标窗口，新一次注入前回退
        self._last_inject_text = ""
        self._last_inject_window = None
        self._cur_window = None
        # 停止中标志：尾部冲刷窗口内 worker 仍按 LISTENING 解码，可能 emit
        # partial_text；该信号若在 _stop_listening 清空字幕之后才投递，会让
        # 字幕残留旧文本。置位期间禁止上抛 partial（final 由 finish() 兜底）。
        self._stopping = False
        # 实际打进屏幕的文本（含 _insert_space 补的空格）。与 _live_injected 的
        # 区别：后者是 ASR 文本，前者才是目标应用里真实存在的字符。结束时用它
        # 与 final 比对，才能算出「已注入却不被最终结果认可」的多余字符（如
        # ASR 中间状态吐出的孤立字母 v 实时上屏后又被模型修正掉）。
        self._screen_text = ""
        # 音频降噪状态（弱麦补偿）：带通 IIR 的递归状态 + 软门的噪声底历史。
        # feed_audio 由采集线程单线程调用，无需加锁。
        self._hp_x = 0.0   # 高通输入状态 x[n-1]
        self._hp_y = 0.0   # 高通输出状态 y[n-1]
        self._lp_y = 0.0   # 低通输出状态 y[n-1]
        self._gate_hist = []   # 最近 ~2 秒块 rms 历史（软门噪声底估计）
        _a = float(np.exp(-2.0 * np.pi * self._BP_HP_FC / float(self.cfg.sample_rate)))
        _b = float(1.0 - np.exp(-2.0 * np.pi * self._BP_LP_FC / float(self.cfg.sample_rate)))
        self._bp_a, self._bp_b = _a, _b   # 高通系数 a、低通系数 b
        self._gate_frame = max(8, int(self.cfg.sample_rate * self._GATE_FRAME_MS / 1000))
        self.paused = bool(getattr(self.cfg, "paused", False))  # 右键菜单「暂停/开始」；重启后保留（config 持久化）
        # 语音停顿断句：能量检测短停顿 → 在停顿处插入空格
        self._silence_s = 0.0          # 当前连续静音时长（worker 线程）
        self._pending_pause = False    # 已检测到≥断句阈值的静音（worker 线程）
        self._insert_space = False     # 声音回来了，下一段 delta 前插一个空格
        self._has_voice = False        # 本次听写是否已出现过语音（区分句首/句中停顿）
        self._carry_space = False      # 上次听写结束于停顿 → 新句开头补空格
        self._last_stop_ts = 0.0       # 上次听写结束时刻（跨次停顿判定）
        # 按住说话标志：快捷键/手机端按下期间 True，禁用停顿自动结束（按住语义：
        # 按住持续听写，松开才停止；否则停顿自动结束→回IDLE→on_press自动重复→重复注入）
        self._hold_listen = False
        # 唤醒词命中：空闲时开始听写（听写中忽略，避免误结束）
        self.wake_detected.connect(self._on_wake_detected)

        # 音频队列（PortAudio -> worker）
        self._audio_q = queue.Queue(maxsize=200)
        self._worker = None
        self._stop_evt = threading.Event()
        self._state_lock = threading.Lock()

    # ---- 状态（线程安全）----
    def _get_state(self):
        with self._state_lock:
            return self.state

    def _set_state(self, st):
        with self._state_lock:
            self.state = st

    # ---- 生命周期 ----
    def start(self):
        """启动引擎：加载模型、注册采集/KWS、启动工作线程。"""
        try:
            self._asr = asr.StreamAsr(self.cfg)
            self._semantic = None
            if self.cfg.semantic_enabled:
                from . import semantic as _sem
                self._semantic = _sem.get_classifier()
                self._semantic.load()   # bge 缺失则 loaded=False，不影响采集
            self._punct = None
            if self.cfg.punct_enabled:
                from . import punct as _punct
                self._punct = _punct.get_restorer()
                self._punct.load()      # 标点模型缺失则退化原样输出
            # 同音字白名单（活的词表）：同音时优先用白名单里的写法
            from . import whitelist as _wl
            self._whitelist = _wl.get_manager()
            self._wl_log = []            # 本次命中的 [(白名单词, 原文片段)]
            self.apply_whitelist_settings()
            self._mic = None
            self._esp32 = None
            # 音源：mic=本机麦克风 / phone=网络 WS 音频（无本机采集）
            # ESP32 无线麦：硬件尚未定型（2026-12-29 产品决策从 UI 移除），
            # 若旧配置残留 input_source=="esp32" 则回退为本机 mic，避免启动即连 ESP32。
            if self.cfg.input_source == "esp32":
                print("[engine] 检测到已移除的 ESP32 输入源，回退为本机麦克风（mic）")
                self.cfg.input_source = "mic"
                self.cfg.save()
            if self.cfg.input_source == "mic":
                self._mic = audio.MicCapture(self.cfg, self._on_audio_cb)
            # input_source=="phone"：本机不采集，只有网络 WS 喂 audio_q
            if self.cfg.enable_kws:
                try:
                    self._kws = kws.WakeWordKws(self.cfg)
                    self._kws.start()
                except Exception as e:
                    # 按需下载：KWS 模型未下载（缺失）时不阻断启动，仅关闭唤醒词
                    print(f"[engine] KWS 模型不可用，唤醒词已关闭（可在「文件 → 模型下载」下载）: {e}")
                    self._kws = None
                if self._kws is not None:
                    # 启动时按配置同步词表（默认"我说"→ 词表只含配置词，设定即生效）
                    try:
                        self._kws.set_keywords(self.cfg.wake_words)
                    except Exception as e:
                        print(f"[engine] KWS 词表同步失败: {e}")
                    # ASR 唤醒流：空闲时用 ASR 识别 + 拼音匹配自定义唤醒词
                    # （KWS 对非"我说"词真实人声不可靠，ASR 识别任意中文词）
                    try:
                        with self._asr.lock:
                            self._wake_stream = self._asr.recognizer.create_stream()
                    except Exception as e:
                        print(f"[engine] ASR 唤醒流创建失败: {e}")
            self._worker = threading.Thread(target=self._audio_loop, name="vt-worker", daemon=True)
            self._worker.start()
            if self._mic:
                self._mic.start()
            if self._esp32:
                self._esp32.start()
            # 按 input_source 决定本机采集是否喂入队列：
            # 各音源共用 _audio_q，多路同时开会让底噪块与语音块交错入队
            # （40ms 一换源），打断语音连续性 → 识别乱码。必须二选一。
            if self._mic:
                self._mic.set_active(self.cfg.input_source == "mic")
            if self._esp32:
                self._esp32.set_active(True)
            print(f"[engine] 引擎启动完成（ASR+KWS+MIC+worker，"
                  f"输入源={self.cfg.input_source}）")
        except Exception as e:
            self.error.emit(f"启动失败: {e}")
            raise

    def stop(self):
        self._stop_evt.set()
        self._verifying = False
        self._verify_buf = []
        self._verify_s = 0.0
        if self._mic:
            self._mic.stop()
        if self._esp32:
            self._esp32.stop()
        if self._worker:
            self._worker.join(timeout=3)
            self._worker = None
        if self._kws:
            self._kws.stop()
        self.overlay.hide_idle()

    def apply_subtitle(self):
        """根据配置显示/隐藏字幕浮窗（勾选「字幕」后显示）。"""
        if self.cfg.subtitle_enabled:
            try:
                self.subtitle._relayout()   # 先定位（兔头上一行）
                self.subtitle.show()
                print(f"[engine] 字幕显示: geom={self.subtitle.geometry()}")
            except Exception as e:
                print(f"[engine] 字幕显示失败: {e}")
        else:
            self.subtitle.hide()
            print("[engine] 字幕隐藏（未勾选）")

    def set_wake_words(self, words):
        """更新唤醒词（用户 UI 调用）。

        唤醒词存 cfg.wake_words，供 **ASR 唤醒检测** 使用（支持任意自定义中文词，
        拼音模糊匹配容错同音）。同时同步 KWS 词表（KWS 只对"我说"可靠，作快速通道）。
        返回 (ok, unsupported_list)。词为空则不改。
        """
        words = [w.strip() for w in words if w and w.strip()]
        if not words:
            return True, []
        self.cfg.wake_words = words
        self.cfg.save()
        self._wake_words = list(words)
        if self._kws:
            try:
                self._kws.set_keywords(words)
            except Exception as e:
                print(f"[engine] KWS 词表同步失败: {e}")
        return True, []

    def set_asr_model(self, model_name, accurate=None):
        """切换 ASR 模型（用户 UI 调用）。后台加载，避免主线程卡死。

        返回 (ok, msg)。sherpa-onnx 加载大模型（双语 2026 约 160MB）需数秒，
        同步构造会阻塞 UI 主线程（勾选「中英混合」时设置界面卡死几秒，2026-12-28
        用户反馈）。改为后台线程构造新 recognizer，完成经 _asr_rebuilt 信号回
        主线程替换 self._asr（worker 空闲态不碰 _asr，替换安全）。
        """
        if self._get_state() == STATE_LISTENING:
            self._stop_listening()
        self.cfg.asr_model = model_name
        if accurate is not None:
            self.cfg.asr_accurate = accurate

        def _build():
            try:
                new_asr = asr.StreamAsr(self.cfg)
            except Exception as e:
                self.error.emit(f"模型切换失败: {e}")
                return
            self._asr_rebuilt.emit(new_asr)

        threading.Thread(target=_build, name="vt-asr-rebuild", daemon=True).start()
        return True, f"正在后台加载模型：{model_name}"

    def _on_asr_rebuilt(self, new_asr):
        """模型后台加载完成（主线程槽）：替换 recognizer 并保存配置。"""
        self._asr = new_asr
        try:
            self.cfg.save()
        except Exception:
            pass
        print(f"[engine] ASR 模型已切换：{self.cfg.asr_model}")

    # ---- 音频输入源切换（主线程：设置界面调用）----
    def set_input_source(self, src: str):
        """切换输入源：'mic'（本机麦克风）/ 'phone'（网络 WS 音频）/ 'esp32'（ESP32 无线麦）。

        各音源共用 _audio_q，必须二选一，否则交错入队导致识别错乱。
        2026-12-17 修复：启动时只按初始 input_source 创建一个采集对象，切换到
        另一音源时原实现只 set_active → 目标对象是 None 就永远不采集（死音源，
        勾选「ESP32麦」后无任何音频、状态恒"未连接"）。现缺哪个补哪个。
        """
        self.cfg.input_source = src
        if src == "esp32" and self._esp32 is None:
            try:
                from . import esp32 as _esp32_mod
                self._esp32 = _esp32_mod.Esp32Capture(self.cfg, self._on_audio_cb)
                self._esp32.start()
                print(f"[engine] 补建 ESP32 采集: "
                      f"{self.cfg.esp32_host}:{self.cfg.esp32_port}")
            except Exception as e:
                print(f"[engine] 补建 ESP32 采集失败: {e}")
        if src == "mic" and self._mic is None:
            try:
                from . import audio as _audio_mod
                self._mic = _audio_mod.MicCapture(self.cfg, self._on_audio_cb)
                self._mic.start()
                print("[engine] 补建本机 mic 采集")
            except Exception as e:
                print(f"[engine] 补建 mic 采集失败: {e}")
        if self._mic:
            self._mic.set_active(src == "mic")
        if self._esp32:
            self._esp32.set_active(src == "esp32")
        print(f"[engine] 输入源切换为 {src}")
    def restart_esp32_capture(self):
        """ESP32 IP/端口改变后重启连接（主线程从 settings_form 调用）。
        stop 旧线程，新建 Esp32Capture 对象并 start，新 IP/端口立即生效。
        """
        if self._esp32 is None:
            # 当前不是 esp32 音源，创建一个新实例
            from . import esp32 as _esp32_mod
            self._esp32 = _esp32_mod.Esp32Capture(self.cfg, self._on_audio_cb)
            self._esp32.start()
            self._esp32.set_active(self.cfg.input_source == "esp32")
            print(f"[engine] ESP32 采集创建 + 启动: {self.cfg.esp32_host}:{self.cfg.esp32_port}")
            return
        # 已有实例：stop 后重建（新 IP/端口）
        self._esp32.stop()
        self._esp32 = None
        from . import esp32 as _esp32_mod
        self._esp32 = _esp32_mod.Esp32Capture(self.cfg, self._on_audio_cb)
        self._esp32.start()
        self._esp32.set_active(self.cfg.input_source == "esp32")
        print(f"[engine] ESP32 采集已重启: {self.cfg.esp32_host}:{self.cfg.esp32_port}")


    # ---- 手机端「空格」按钮（ws 线程 → 主线程注入）----
    def request_insert_space(self):
        """线程安全：在目标窗口插入一个空格（手机端「空格」按钮调用）。"""
        self._manual_space_req.emit()

    def _on_manual_space(self):
        """主线程：人为插入一个空格，用于手动分隔两段语音。"""
        try:
            inject.inject_space()
            print("[engine] 手动插入空格（手机端按钮）")
        except Exception as e:
            self.error.emit(f"插入空格失败: {e}")

    # ---- 音频降噪（弱麦补偿，2026-11-22）----
    def _denoise(self, x):
        """带通滤波 + 软噪声门，提升弱麦信噪比（实测 SNR +18dB，10→28dB）。

        纯 numpy IIR 实现（无 scipy 依赖），状态跨块保持（_hp_x/_hp_y/_lp_y）。
        软门门限 = 过去 2 秒块 rms 的 10 分位（噪声底）× _GATE_RATIO，
        增益下限 _GATE_FLOOR（不完全静音，避免误杀弱语音）。
        """
        n = len(x)
        if n == 0:
            return x
        a, b = self._bp_a, self._bp_b
        hx, hy, ly = self._hp_x, self._hp_y, self._lp_y
        y = np.zeros(n, dtype=np.float32)
        # 一阶高通（去低频底噪）串一阶低通（去高频宽带噪声）
        for i in range(n):
            v = float(x[i])
            hy = a * (hy + v - hx)
            hx = v
            ly = ly + b * (hy - ly)
            y[i] = ly
        self._hp_x, self._hp_y, self._lp_y = hx, hy, ly
        # 软噪声门（块粒度）：静音段按 (rms/门限)^2 平滑衰减
        frame = self._gate_frame
        hist = self._gate_hist
        for i in range(0, n, frame):
            seg = y[i:i + frame]
            if seg.size < 8:
                continue
            r = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
            hist.append(r)
            if len(hist) > 50:   # 约 2 秒历史
                hist.pop(0)
            fl = float(np.percentile(hist, 25))   # 噪声底（25 分位，稳健）
            th = max(fl * self._GATE_RATIO, self._GATE_TH_MIN)
            g = min(1.0, max(self._GATE_FLOOR, (r / th) ** 2))
            if g < 1.0:
                y[i:i + frame] = seg * g
        return y

    # ---- 音频入口（任意线程：采集/WS/测试，只入队）----
    def feed_audio(self, block):
        """线程安全地喂入音频块（16kHz float32），由 worker 线程处理。

        处理顺序：损坏样本过滤 →（采样环境噪音则旁路不入队）→ mic_gain 预放大
        → 带通+软门降噪 → 环境噪音谱减降噪 → 入队。

        过滤损坏样本：本机板载 Realtek 麦克风经微软通用驱动，会间歇性混入
        ±Inf/NaN 或远超 [-1,1] 的 float32 满值爆音（实测 |x|~1e4~3e38）。
        这类样本若直接喂给 ASR/KWS，会变成满幅爆音导致转写错乱（"完全不相关
        的字"）。这里统一把非有限值或 |x|>1.0 的样本置 0（静音），只留真实语音。
        置 0 在放大/降噪之前，坏样本不会被重新放大、也不会污染噪声底估计。
        """
        try:
            if block is not None and getattr(block, "size", 0):
                arr = block
                # 全块正常（有限且 |x|<=1.0）直接入队；否则拷贝后坏样本置 0
                if not np.isfinite(arr).all() or np.abs(arr).max() > 1.0:
                    arr = np.asarray(arr, dtype=np.float32).copy()
                    bad = ~np.isfinite(arr) | (np.abs(arr) > 1.0)
                    arr[bad] = 0.0
                # 采样环境噪音：捕获原始块（坏样本过滤后，不经放大/降噪），
                # 不入队（避免把这段噪音喂给 ASR/KWS 造成误识别）。采样满自动结束。
                if self._sampling:
                    b = np.asarray(arr, dtype=np.float32).ravel()
                    self._sample_buf.append(b)
                    self._sample_len += b.size
                    if self._sample_len >= self._sample_target:
                        self._sampling = False
                    return
                # 麦克风预放大（弱麦补偿）：只放大真实语音，越界 clamp 到 [-1,1]
                g = float(getattr(self.cfg, "mic_gain", 1.0) or 1.0)
                if g != 1.0:
                    arr = np.clip(np.asarray(arr, dtype=np.float32) * g, -1.0, 1.0)
                # 降噪（带通 + 软门）：mic_gain 对 SNR 无益（语音与噪声同比放大），
                # 真正的弱麦补偿靠削掉低频/高频噪声底、压静音段噪声。
                if getattr(self.cfg, "denoise_enabled", True):
                    arr = self._denoise(arr)
                # 环境噪音谱减降噪（2026-12-16 任务书）：在 _denoise 之后叠加，可同时开启
                arr = self._apply_noise_denoise(arr)
                # 流式谱减降噪有约 n_fft-hop 样本延迟：首块被缓冲无输出（空数组），
                # 不入队（避免喂空块给 ASR/KWS）。
                if getattr(arr, "size", 0) == 0:
                    return
            else:
                arr = block
            self._audio_q.put_nowait(arr)
        except queue.Full:
            pass  # 队列满则丢块（应极少）

    # ---- 环境噪音谱减降噪（2026-12-16 任务书）----
    def _load_noise_profile(self):
        """懒加载噪音频谱：noise_profile_path 或用户数据目录 noise_profile.npz。

        成功返回 (noise, sr, n_fft, hop)，缓存 self._noise_profile；失败返回 None。
        """
        from . import noise as _noise, paths as _paths
        p = (getattr(self.cfg, "noise_profile_path", "") or "").strip()
        if not p:
            p = str(_paths.USER_DIR / "noise_profile.npz")
        r = _noise.load_profile(p)
        if r is not None:
            self._noise_profile = r[0]
            self._noise_stream = None   # 换谱后重建流
        return r

    def _apply_noise_denoise(self, block):
        """环境噪音谱减降噪（在 _denoise 带通+软门之后叠加）。

        仅 cfg.noise_denoise_enabled 且噪音频谱已加载时生效；首次开启/重新采样后
        懒加载并建 DenoiseStream。不改采样率/位深/长度。失败原样返回（不阻断）。
        """
        try:
            if not getattr(self.cfg, "noise_denoise_enabled", False):
                if self._noise_stream is not None:
                    self._noise_stream.flush()
                return block
            if self._noise_profile is None:
                self._load_noise_profile()
            if self._noise_profile is None:
                return block
            if self._noise_stream is None:
                from . import noise as _noise
                self._noise_stream = _noise.DenoiseStream(self._noise_profile)
            return self._noise_stream.process(block)
        except Exception:
            return block

    def is_esp32_connected(self):
        """ESP32 是否处于已连接状态（设置界面状态轮询用）。"""
        try:
            return bool(self._esp32 is not None and self._esp32.is_connected())
        except Exception:
            return False

    def sample_environment_noise(self, seconds=3.0):
        """从当前激活音源采样环境噪音（阻塞，须在后台线程调用）。

        采样期间 feed_audio 旁路不入队（不喂 ASR/KWS），采集原始块（不经降噪），
        计算噪音频谱并保存，缓存到 self._noise_profile。
        返回 (noise, 底噪 dBFS)；失败返回 None。
        """
        import time as _time
        from . import noise as _noise, paths as _paths
        target = int(seconds * float(getattr(self.cfg, "sample_rate", 16000) or 16000))
        self._sampling = True
        self._sample_buf = []
        self._sample_len = 0
        self._sample_target = target
        t0 = _time.time()
        # 等待采样满（feed_audio 在 _sampling 时填充 buf）；超时兜底（防音源无数据）
        while self._sampling and _time.time() - t0 < seconds + 3.0:
            _time.sleep(0.05)
        self._sampling = False
        if not self._sample_buf:
            return None
        x = np.concatenate(self._sample_buf)
        noise, n_fft, hop = _noise.compute_profile(x)
        if noise is None:
            return None
        p = (getattr(self.cfg, "noise_profile_path", "") or "").strip()
        if not p:
            p = str(_paths.USER_DIR / "noise_profile.npz")
        try:
            _noise.save_profile(p, noise, self.cfg.sample_rate, n_fft, hop)
            print(f"[noise] 已保存噪音频谱: {p} ({len(self._sample_buf)} 块, "
                  f"{self._sample_len} 样本)")
        except Exception as e:
            print(f"[noise] 保存噪音频谱失败: {e}")
        self._noise_profile = noise
        self._noise_stream = None   # 换谱后重建流
        rms = float(np.sqrt(np.mean(x.astype(np.float64) ** 2)) + 1e-12)
        db = 20.0 * np.log10(rms)
        return noise, db

    # ---- PortAudio 回调（采集线程，只入队）----
    def _on_audio_cb(self, block):
        self.feed_audio(block)

    # ---- AudioWorker 线程：统一处理音频 ----
    def _audio_loop(self):
        while not self._stop_evt.is_set():
            try:
                block = self._audio_q.get(timeout=0.05)
            except queue.Empty:
                self._drain_decode()
                continue
            st = self._get_state()
            if st == STATE_LISTENING:
                if self._asr:
                    self._asr.feed(block)
                self._track_pause(block)   # 能量静音检测：短停顿 → 插入空格
                # 并行声纹验证：听写的同时收集音频判定身份（2026-11-24）。
                # 音频既喂 ASR 又喂验证缓冲，验证不通过才丢弃本次听写。
                if self._verifying:
                    self._feed_verify(block)
            elif self._verifying:
                # 兜底：验证状态残留（理论上不达，松开时会取消）。收集避免卡状态。
                self._feed_verify(block)
            else:
                # 空闲唤醒监听：静音块不喂 KWS/ASR（静音不可能是唤醒词）。
                # 2026-12-29 实测：mic 持续采静音每 40ms 喂 KWS + ASR 唤醒流并
                # 推理，空闲 CPU 高达约 1.7 核（"快捷方式无响应"根因）。静音门限
                # 跳过推理：安静房间几乎全静音块 → 空闲 CPU 应骤降。
                if self._is_silent_block(block):
                    self._on_wake_silence(block)
                    # 2027-01-01 修复：fresh 话语后的尾部静音也喂给唤醒流。
                    # 流式 ASR 唤醒模型有 ~1.15s 的 is_ready 门槛，短唤醒词（"我说"约0.5s）
                    # 只喂语音块永远解不出文本；补尾部静音凑够门槛就能解出（实测 +0.77s）。
                    if self._wake_utterance_fresh and self._wake_stream is not None:
                        self._wake_trail_s += len(block) / float(self.cfg.sample_rate)
                        if self._wake_trail_s <= 1.5:
                            self._feed_wake_asr(block)
                        else:
                            self._wake_utterance_fresh = False
                            self._reset_wake_stream()
                else:
                    # 话语起始：从静音 → 有声音，标记新鲜度（是否紧跟足够静音）
                    if self._wake_was_silent:
                        self._wake_on_speech_start()
                    self._wake_silence_s = 0.0
                    if self._kws:
                        self._kws.feed(block)
                    # ASR 唤醒检测（自定义唤醒词）：识别 + 拼音模糊匹配
                    self._feed_wake_asr(block)
                    # 2027-01-01 诊断：累积空闲期唤醒音频，句子结束（静音）时转储分析
                    try:
                        self._wake_utbuf.append(block.copy())
                    except Exception:
                        pass
            self._drain_decode()
        # 退出前清空
        self._drain_decode()

    def _wake_on_speech_start(self):
        """worker 线程：静音→有声转折处调用，维护唤醒话语新鲜度。

        2027-01-01 不敏感根因修复：旧逻辑每次"静音→有声"都把
        _wake_utterance_fresh 重算为 _wake_silence_ok。用户说"我说"时
        两字之间常有 <0.35s 的换气/停顿，第二字被当成"新话语起始"，
        此时 silence_ok=False → fresh 被清成 False → KWS 随后检测到
        '我说' 却因 fresh=False 被静音门控丢弃（日志实测 4 次检出只过 1 次）。
        修复：只有"静音累计达标（≥WAKE_MIN_SILENCE_SECONDS）后的新话语"
        才重算 fresh 并重置唤醒流；同一句话内的短停顿只保持原 fresh 状态，
        不重置流、不清新鲜度。
        """
        self._wake_trail_s = 0.0
        if self._wake_silence_ok:
            self._wake_utterance_fresh = True
            self._wake_silence_ok = False
            # 新话语从足够静音后开始：重置唤醒流，让本句独立分析
            self._reset_wake_stream()
        self._wake_was_silent = False
        print(f"[wake] 话语起始 fresh={self._wake_utterance_fresh}", flush=True)

    def _on_wake_silence(self, block):
        """worker 线程：空闲期检测到静音块，累积静音时长。

        累积 ≥ WAKE_MIN_SILENCE_SECONDS → 置 _wake_silence_ok，表示下一段话语
        可视为"新鲜"（紧跟静音）。静音本身不喂 KWS/ASR（静音不可能是唤醒词）。
        """
        if block is None or block.size == 0:
            return
        # 2027-01-01 诊断：句子结束（静音回来）→ 把本句唤醒音频转储为 wav
        if self._wake_utbuf:
            try:
                import wave as _wave
                buf = np.concatenate(self._wake_utbuf)
                self._wake_utbuf = []
                self._wake_ut_n += 1
                p = f"D:\\VoiceType_Data\\logs\\wake_ut_{self._wake_ut_n}.wav"
                with _wave.open(p, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(self.cfg.sample_rate)
                    wf.writeframes((np.clip(buf, -1, 1) * 32767).astype(np.int16).tobytes())
                print(f"[wake] 转储唤醒音频 {p} ({len(buf)/self.cfg.sample_rate:.2f}s)", flush=True)
            except Exception as e:
                print(f"[wake] 转储失败: {e}", flush=True)
        self._wake_silence_s += len(block) / float(self.cfg.sample_rate)
        if self._wake_silence_s >= self.WAKE_MIN_SILENCE_SECONDS:
            if not self._wake_silence_ok:
                print(f"[wake] 静音累计达标 {self._wake_silence_s:.2f}s → 下一句可命中", flush=True)
            self._wake_silence_ok = True
        self._wake_was_silent = True

    def _reset_wake_stream(self):
        """worker 线程：重置唤醒 ASR 流（新话语独立分析）。持锁防并发。"""
        if self._wake_stream is None:
            return
        try:
            with self._asr.lock:
                self._asr.recognizer.reset(self._wake_stream)
        except Exception:
            pass

    def _feed_wake_asr(self, block):
        """worker 线程：空闲时用 ASR 识别 + 拼音模糊匹配自定义唤醒词。

        KWS 模型只对出厂训练过的"我说"真实人声可靠；用户自定义词（喵喵/你好等）
        走 ASR 识别（任意中文词都能识别），再用音节级拼音匹配容错同音错字
        （"我说"识别成"或说"仍命中）。命中 → wake_detected（主线程开始听写）。

        静音门控（2026-12-31 修复误触发）：仅当本话语**紧跟足够静音**
        （_wake_utterance_fresh）才允许命中——真正唤醒词是安静中开口说出的
        独立语句；连续背景音频（旁侧手机播放视频等）无静音间隙，不会被误触发。
        话语一旦超出唤醒词音节窗口（未在开头命中），即解除新鲜，防后续长句中
        的任意"我说"-近音片段被误认。
        """
        if self._wake_stream is None or block is None or block.size == 0:
            return
        sr = self.cfg.sample_rate
        # 与主线程 begin()/finish() 共用同一把锁：sherpa-onnx 非线程安全，
        # 两线程并发 decode 同一 recognizer/stream 会访问冲突(0xc0000005)直接崩溃。
        with self._asr.lock:
            self._wake_stream.accept_waveform(sr, block.astype(np.float32))
            while self._asr.recognizer.is_ready(self._wake_stream):
                self._asr.recognizer.decode_stream(self._wake_stream)
            try:
                txt = self._asr.recognizer.get_result_all(self._wake_stream).text.strip()
            except Exception:
                return
        if not txt:
            return
        # 2027-01-01 诊断：打印唤醒 ASR 识别文本
        if self._wake_utterance_fresh:
            print(f"[wake] ASR 唤醒文本={txt!r}", flush=True)
        # 静音门控：非"紧跟静音的新鲜话语"绝不命中（背景音频防误触发）。
        if not self._wake_utterance_fresh:
            if len(txt) >= 20:
                self._reset_wake_stream()
            return
        w = wake_match.match_wake(txt, self._wake_words)
        if w:
            print(f"[engine] ASR 唤醒命中: {w!r}（识别 {txt!r}）")
            self._wake_utterance_fresh = False   # 已消费
            self._reset_wake_stream()
            self.wake_detected.emit(w)
            return
        # 话语已超出唤醒词音节窗口（未在开头命中）→ 解除新鲜，本段不再命中，
        # 防连续音频（无静音）中后续"我说"-近音片段被误认。
        max_syl = max((len(wake_match.to_syllables(x or "")) for x in self._wake_words), default=0)
        if max_syl and len(wake_match.to_syllables(txt)) > max_syl + 1:
            self._wake_utterance_fresh = False
        # 累积文本过长（非唤醒词长句）→ reset，防无限增长
        if len(txt) >= 20:
            self._reset_wake_stream()

    def _drain_decode(self):
        """解码待处理块并上抛结果。在 worker 线程调用。"""
        if self._get_state() == STATE_LISTENING and self._asr:
            try:
                has, text, is_final, spelled = self._asr.decode_pending()
                if has and text and self.cfg.show_partial and not self._stopping:
                    # _stopping：尾部冲刷窗口内不上抛——该信号会在
                    # _stop_listening 清空字幕之后才投递，导致字幕残留旧文本；
                    # 冲刷出的尾部文本由 finish() → _inject 统一兜底注入。
                    self.partial_text.emit(text)
                    # 实时增量注入：边说边把新增文字注入目标应用（主线程计算 delta）。
                    # 拼读代码（spelled=True）不实时注入——实时改写会让前后
                    # partial 前缀失配，触发"回退多余字符"（退格+重打）→ 延迟+跳动；
                    # 只做字幕反馈，等 finish 一次性注入 compact 结果（over 立即终止）。
                    if (self.cfg.live_inject and self.cfg.live_inject_ui
                            and not spelled):
                        self._live_inject_req.emit(text)
                # 端点检测：用户停顿(rule2 约1.2s)或达最长句长 → 自动结束听写并注入
                if is_final:
                    self._auto_stop_req.emit()
            except Exception as e:
                self.error.emit(f"识别异常: {e}")
        elif self._kws:
            try:
                found = self._kws.decode_pending()
                for kw in found:
                    # 2027-01-01 诊断
                    print(f"[wake] KWS 检测到={kw!r} fresh={self._wake_utterance_fresh}", flush=True)
                    # 静音门控：KWS 同样只认"紧跟静音的新鲜话语"（防背景音频误触发）
                    if not self._wake_utterance_fresh:
                        continue
                    self._wake_utterance_fresh = False   # 已消费
                    self.wake_detected.emit(kw)
            except Exception as e:
                print(f"[engine] kws decode error: {e}")

    # ---- 语音停顿检测（worker 线程）：短停顿 → 插入空格 ----
    # 能量 RMS 低于此值视为静音（float32 [-1,1]）。
    # 2026-11-23 修复：本机弱麦正常说话 RMS 实测仅 0.0039~0.0044（-48dBFS），
    # 原 0.015 阈值过高 → 整句语音被误判为"静音" → 听写被提前终止、音频未喂足
    # 给 ASR（解码块数仅 2），识别残破。server 用同款麦但驱动不同 RMS 更高能过阈。
    # 降到 0.002：弱麦语音(0.004) 可越过，底噪(~0.001) 仍在下方，可区分语音与底噪。
    PAUSE_RMS_THRESH = 0.002
    # 唤醒词静音门控（2026-12-31）：唤醒词必须紧跟 ≥此秒数 的静音才命中。
    # 连续背景音频（手机视频等）无静音间隙 → 不满足 → 不误触发听写。
    # 0.35s：比断句(0.5s)略短，普通"停顿后开口说话"都能满足，又足以挡住连续噪声。
    WAKE_MIN_SILENCE_SECONDS = 0.35
    # 唤醒后宽限期（2027-01-01）：唤醒词被唤醒流消费后，听写 ASR 从空白开始，
    # 此时用户往往还在停顿。若立即端点检测（≈1.2s 静音）会自动结束→空注入，
    # 用户感觉"没反应"。唤醒后至少等 WAKE_GRACE_SECONDS 秒才允许停顿自动结束，
    # 给用户接着说内容的时间。
    WAKE_GRACE_SECONDS = 3.0
    # 断句静音阈值：静音持续 ≥0.5s 且之后声音回来 → 视为中间停顿，插入空格。
    PAUSE_SPACE_SECONDS = 0.5
    # 尾字保护：停止前等待"在途尾部音频"入流的最大窗口（秒）。
    # = 设备输入延迟≈40ms + 采集块 40ms + 余量 0.02；结束前已静音够久可折减为 0。
    # 2026-11-21 从 0.14 降到 0.10：用户反馈"延时较长"，over 后的人为等待
    # （_flush_tail_audio 的 time.sleep）是感知延迟的一部分。0.10s 仍 > 设备
    # 在途 80ms，能保住尾字，但少空等 40ms。
    TAIL_FLUSH_SECONDS = 0.10

    # ---- 音频降噪（弱麦补偿，2026-11-22）----
    # 板载弱麦原始音频 SNR 实测仅 9~13dB，且 mic_gain 整体放大对 SNR 无益
    # （语音与噪声同比放大）。ASR 在低 SNR 下会反复幻觉出非规整重复
    # （"看有没有试看有没有""老吴就这么长我老吴就就到你这里"），这类重复
    # 非 "ABAB" 结构，collapse_repeats 无法折叠 → 只能从源头提 SNR。
    # 频谱实测：0-100Hz 低频噪声占 27.7%、2-4kHz 宽带噪声占 23.7%。
    #   1) 带通 = 一阶高通 120Hz + 一阶低通 5500Hz：削掉上述两段噪声底，
    #      人声能量集中在 200-4kHz，基本无损。
    #   2) 软噪声门：静音段噪声按 (rms/门限)^2 平滑衰减，门限 = 过去 2 秒
    #      块 rms 的 10 分位（噪声底）× 3；下限 0.2 避免误杀弱语音。
    # 实测 SNR 9.6→28.2dB、12.5→30.6dB（+18dB），最响语音块保留 99.4%。
    _BP_HP_FC = 120.0      # 高通截止（去风扇/哼声/电流低频噪声）
    _BP_LP_FC = 5500.0     # 低通截止（去高频宽带噪声，保 2-4kHz 人声高频）
    _GATE_RATIO = 2.0      # 门限 = 噪声底 × 2（须明显低于语音 rms，否则语音被误压）
    _GATE_FLOOR = 0.2      # 门增益下限（不完全静音，保护弱语音）
    # 门限下限，防止噪声底估计过小导致门限过低。2026-11-23：0.008→0.002。
    # 根因（V20261123_HHMM）：本机弱麦整句语音帧 rms 仅 0.004~0.007，全部低于
    # 原下限 0.008 → 软门把整句当"接近噪声"压掉（合成信号实测：强字增益仅 0.40、
    # 句尾弱字 0.17=噪声同级）→ 句尾最弱的字（"试"）被压进底噪，ASR 听不见直接丢，
    # 表现为"vt输入测"丢尾字且时好时坏（第3次该字能量过线才识别出来）。
    # 改 0.002 后门限贴着实测噪声底（0.001×2=0.002）走：语音保留 0.85~0.86，
    # 底噪仍压到 0.22（压制噪声的目的不变）。
    _GATE_TH_MIN = 0.002
    _GATE_FRAME_MS = 40    # 门的时间粒度（与采集块一致）

    def _is_silent_block(self, block):
        """块是否为静音（RMS 低于听写断句阈值）。空闲唤醒监听用：静音不喂推理。"""
        if block is None or block.size == 0:
            return True
        try:
            rms = float(np.sqrt(np.mean(block.astype(np.float64) ** 2)))
            return rms < self.PAUSE_RMS_THRESH
        except Exception:
            return False

    def _track_pause(self, block):
        """能量静音检测（worker 线程）。听写中对每块音频调用。

        连续静音 ≥ PAUSE_SPACE_SECONDS 置 pending_pause；之后声音回来
        （能量恢复）→ 置 _insert_space，下一次实时增量注入时在 delta 前
        插入一个空格，实现"停顿处自动加空格"。说完话静音持续到端点
        检测(约1.2s)才结束，此时不插空格（结尾无多余空格）。
        """
        if block is None or block.size == 0:
            return
        rms = float(np.sqrt(np.mean(block.astype(np.float64) ** 2)))
        chunk_s = len(block) / float(self.cfg.sample_rate)
        if rms < self.PAUSE_RMS_THRESH:
            self._silence_s += chunk_s
            if self._silence_s >= self.PAUSE_SPACE_SECONDS and not self._pending_pause:
                self._pending_pause = True
                print(f"[engine] 检测到停顿(静音rms={rms:.4f} {self._silence_s:.2f}s)…")
        else:
            if self._pending_pause:
                # 只有句中停顿才补空格：句首（按下说话→开口的间隙）产生的
                # pending_pause 不插，否则每句话开头都多一个空格。
                if self._has_voice:
                    self._insert_space = True
                    print(f"[engine] 声音继续(rms={rms:.4f}) → 插入空格")
                self._pending_pause = False
            self._silence_s = 0.0
            self._has_voice = True

    # ---- 实时增量注入（主线程）----
    def _on_wake_detected(self, kw):
        """唤醒词命中（主线程）：空闲时开始听写；听写中忽略。"""
        if self.paused:
            return
        if self._get_state() == STATE_IDLE:
            print(f"[engine] 唤醒词命中: {kw!r} → 开始听写")
            self._start_listening()
            # 2027-01-01：唤醒后设宽限期，期间忽略停顿自动结束（见 _on_auto_stop）
            self._wake_grace_until = time.time() + self.WAKE_GRACE_SECONDS
            self._wake_grace_logged = False

    def _on_live_inject(self, text):
        """听写过程中：把新增的文字实时注入目标应用（主线程）。

        delta 计算：新文本必须是在已注入文本基础上追加（startswith），
        此时才注入新增部分；否则（ASR 回退/改写）跳过，避免错位/重复。
        仅在听写中注入（停止后由 _inject 补剩余）。
        """
        if self._get_state() != STATE_LISTENING:
            return
        # 折叠模型病理性重复（"撰写的文字中"xN / "目前目前"）+ 删句尾幻觉字母，
        # 避免被实时忠实复现；与 _inject 保持同一套清理，保证结束增量对齐。
        text = collapse_repeats(text)
        text = strip_hallucinated_tail(text)
        # 全角→半角 + 英文小写（实时路径同样兜底，与 _inject 保持一致）
        text = asr.normalize_english_case(text)
        if text.startswith(self._live_injected):
            delta = text[len(self._live_injected):]
        else:
            return  # 文本被改写，无法安全增量 → 等结束时兜底
        if not delta:
            return
        # 2026-11-22：不再插入断句空格。断句空格会进入 _screen_text 但不在
        # _live_injected（纯 ASR 文本）里，导致结束时按 _live_injected 回退退格
        # 时错位（删错字符/多删空格），且中英混排下空格本身就是乱源
        # （用户实测 "有大 有大量" 即断句空格所致）。词间空格交给标点恢复/用户。
        self._live_injected = text
        self._screen_text += delta   # 记录真实上屏内容（供结束时回退多余字符）
        try:
            inject.inject_text(delta, method=self.cfg.inject_method)
            print(f"[engine] 实时注入: {delta!r}")
        except Exception as e:
            self.error.emit(f"实时注入失败: {e}")

    # ---- 唤醒/快捷键（主线程调用 toggle）----
    def request_toggle(self):
        """线程安全地请求切换（任何线程可调用，转主线程执行）。"""
        self._toggle_req.emit()

    def request_listen(self, start: bool):
        """线程安全：手机端 start/stop（ws 线程调用，只投递不执行）。"""
        self._listen_req.emit(start)

    def _on_auto_stop(self):
        """主线程：停顿自动结束听写。按住说话期间忽略（按住持续听写，松开才停）。"""
        if self._hold_listen:
            print("[engine] 按住说话中，忽略停顿自动结束（松开才停止）")
            return
        # 2027-01-01：唤醒后宽限期内忽略停顿自动结束——唤醒词被唤醒流消费后，
        # 听写 ASR 从空白开始且用户可能还在停顿，立即端点检测会空结束。
        if self._get_state() == STATE_LISTENING and time.time() < self._wake_grace_until:
            if not self._wake_grace_logged:
                print("[engine] 唤醒宽限期内，忽略停顿自动结束")
                self._wake_grace_logged = True
            return
        self._stop_listening()

    def _on_listen_req(self, start: bool):
        """主线程：按住说话语义——start=True 开始听写，False 停止听写。

        供快捷键（按住说话）与手机端 start/stop 使用。状态检查在主线程，避免竞态。
        按住期间置 _hold_listen（禁用停顿自动结束，见 _on_auto_stop）。
        """
        if start:
            # 暂停状态下按快捷键/手机启动：立即解除暂停并恢复听写。
            # （右键菜单的「暂停」不应让快捷键失效——按下即恢复运行）
            if self.paused:
                self.set_paused(False)
            self._hold_listen = True
            st = self._get_state()
            if st == STATE_IDLE:
                self._start_listening()
        else:
            if self.paused:
                return   # 暂停时的松开/停止请求忽略（避免误收尾）
            self._hold_listen = False
            # 并行声纹：松开时取消未完成的验证（音频不完整，不再判定）。
            # 注意不再 return——验证与听写并行，取消验证后仍需停止听写注入。
            if self._verifying:
                self._verifying = False
                self._verify_buf = []
                self._verify_s = 0.0
                print("[engine] 松开取消声纹验证")
            st = self._get_state()
            if st == STATE_LISTENING:
                self._stop_listening()

    def toggle(self):
        """双击浮窗：切换空闲/听写。主线程。暂停时触发即恢复并启动。"""
        if self.paused:
            print("[engine] 暂停中收到触发 → 自动恢复并启动听写")
            self.set_paused(False)
        if self._verifying:
            # 并行声纹：验证与听写并行，取消验证后仍需按状态处理听写（不 return）
            self._verifying = False
            self._verify_buf = []
            self._verify_s = 0.0
            print("[engine] 取消声纹验证")
        if self._get_state() == STATE_IDLE:
            self._start_listening()
        else:
            self._stop_listening()

    def set_paused(self, paused: bool):
        """右键菜单「暂停/启用」。暂停时暂停程序运行（不退出），拦截后续触发。"""
        self.paused = bool(paused)
        # 持久化暂停状态（重启后仍暂停）；快捷键/手机自动恢复也会写回 False。
        try:
            self.cfg.paused = self.paused
            self.cfg.save()
        except Exception as e:
            print(f"[engine] 保存暂停状态失败: {e}")
        # 同步浮窗显示（去掉/加上红色斜杠、更新右键菜单文字），
        # 保证「快捷键自动恢复」后 UI 与引擎状态一致
        if self.cfg.overlay_enabled:
            self.overlay.sync_paused(self.paused)
        if self.paused:
            # 暂停：结束正在进行的听写/验证（注入已说内容），程序常驻但不响应
            if self._verifying:
                self._verifying = False
                self._verify_buf = []
                self._verify_s = 0.0
                print("[engine] 暂停取消声纹验证")
            if self._get_state() == STATE_LISTENING:
                self._stop_listening()
            print("[engine] 已暂停（暂停运行，程序常驻）")
        else:
            print("[engine] 已启用（恢复听写）")

    def _start_listening(self):
        """听写启动入口。声纹识别开启且已注册时，声纹验证与听写**并行**进行。

        2026-11-24 并行方案：原先「先录 VERIFY_SEC 秒验证、通过才听写」在
        push-to-talk（按住说话）下与听写争抢同一段音频——用户按住 F3 说的前
        VERIFY_SEC 秒只验证不识别，且说话不满 VERIFY_SEC 秒就松开会被取消 →
        「声纹识别打开后转写无字」。改为：立即开始听写（音频喂 ASR），
        同时后台并行收集音频做声纹验证；验证不通过才丢弃本次听写。
        """
        if self._get_state() != STATE_IDLE or self._verifying:
            return
        if self.cfg.voiceprint_enabled:
            sp = spk.SpeakerVerifier.get()
            if sp.is_registered():
                self._begin_verify()   # 初始化验证状态（不阻塞听写）
        self._begin_listening()        # 立即听写（与验证并行）

    def _begin_verify(self):
        """声纹验证**初始化**（与听写并行，不阻塞听写）。

        只设 _verifying + 缓冲；真正判定在 _feed_verify（凑满 VERIFY_SEC 后）。
        模型加载失败则跳过验证（_verifying 保持 False，听写照常）。
        """
        try:
            inject.capture_focus()
        except Exception:
            pass
        sp = spk.SpeakerVerifier.get()
        ok, _ = sp.load()
        if not ok:
            print("[engine] 声纹模型未加载，跳过验证")
            return
        self._verifying = True
        self._verify_buf = []
        self._verify_s = 0.0
        print("[engine] 声纹验证中…（与听写并行，需 " + str(spk.VERIFY_SEC) + "s）")

    def _feed_verify(self, block):
        """worker 线程：收集验证音频，满 VERIFY_SEC 后提取 embedding 验证并发结果。

        并行方案：听写期间被 _audio_loop 调用，音频已同时喂给 ASR（不丢字），
        这里只额外收集一份做声纹判定。
        """
        if block is None or block.size == 0:
            return
        self._verify_buf.append(np.asarray(block, dtype=np.float32))
        self._verify_s += len(block) / float(self.cfg.sample_rate)
        if self._verify_s >= spk.VERIFY_SEC:
            self._verifying = False   # 停止收集（避免重复触发）
            try:
                buf = np.concatenate(self._verify_buf)
                ok = spk.SpeakerVerifier.get().verify_audio(buf)
            except Exception as e:
                print(f"[engine] 声纹验证异常: {e}")
                ok = True   # 异常保守放行
            self._verify_done.emit(ok)

    def _on_verify_done(self, ok):
        """主线程：验证结果。通过 → 听写继续（并行方案，听写早已开始）；
        不通过 → 丢弃本次听写（不注入）。"""
        self._verify_buf = []
        self._verify_s = 0.0
        if ok:
            print("[engine] 声纹验证通过（听写继续）")
        else:
            print("[engine] 声纹验证未通过 → 丢弃本次听写")
            self._stop_listening(discard=True)

    def _begin_listening(self):
        """真正进入听写状态（声纹开启且已注册时与声纹验证**并行**；否则直接听写）。

        2026-11-24：改为并行——听写立即开始，音频既喂 ASR 又（并行）喂声纹验证
        缓冲（见 _audio_loop），验证不通过才丢弃，不再先验证后听写、不再丢字。
        """
        if self._get_state() != STATE_IDLE:
            return
        # 先记录光标所在窗口（目标输入框），注入时再把焦点还给它
        try:
            inject.capture_focus()
        except Exception:
            pass
        self._set_state(STATE_LISTENING)
        self._asr.begin()
        # 清空 ASR 唤醒缓冲（进听写前重置，避免唤醒识别残留）
        if self._wake_stream is not None:
            try:
                with self._asr.lock:
                    self._asr.recognizer.reset(self._wake_stream)
            except Exception:
                pass
        self._live_injected = ""   # 新一次听写，清空已注入进度
        self._screen_text = ""
        if hasattr(self, "_wl_log"):
            self._wl_log.clear()   # 清空上次听写的白名单命中记录
        self._stopping = False   # 清除上一次尾部冲刷的停止标志
        self._silence_s = 0.0
        self._pending_pause = False
        self._has_voice = False   # 新一次听写：尚未出现语音（句首不补空格）
        # 记录本次听写的目标窗口（供注入前跨次回退比对）
        try:
            self._cur_window = inject.capture_focus()
        except Exception:
            self._cur_window = None
        # 跨句空格：上次结束于停顿，或与上次间隔 ≥0.8s → 本句开头补一个空格，
        # 把两次按住说话的内容分隔开（否则直接粘连成 "手机麦克风以上"）。
        gap = time.time() - self._last_stop_ts if self._last_stop_ts else 0.0
        self._insert_space = bool(self._carry_space) or gap >= 0.8
        self._carry_space = False
        if self.cfg.overlay_enabled:
            if self.cfg.subtitle_enabled:
                # 字幕启用：听写中隐藏声波图标浮窗（字幕在原位置上方显示），
                # 避免两者叠加看不清（2026-12-02）。听写结束 show_idle 恢复。
                self.overlay.hide()
            else:
                self.overlay.show_active()
        self.subtitle.set_text("")   # 开始听写清空字幕
        self.state_changed.emit(self.state)
        print("[engine] 开始听写")

    def _flush_tail_audio(self):
        """切 IDLE 前冲刷在途尾部音频（主线程调用，状态仍 LISTENING）。

        用户反馈「转写的最后一个字常常被吞」的根因：松开快捷键瞬间，最后一个
        字的音频还压在两处未入流——
          1) 设备采集缓冲：PortAudio 实测延迟 40ms + 采集块 40ms ≈ 80ms 在途；
          2) _audio_q 队列中 worker 尚未消费的块。
        一旦 _stop_listening 先把状态切成 IDLE，_audio_loop 对取出的块按 st
        分流会走 `else: _kws.feed(block)`——真实语音再也没机会喂给 ASR，
        而 finish() 只能对已入流内容补 1.5s 静音解码，救不回没喂进去的音频。

        做两件事：
          1) 等待在途音频到达并被 worker 消费——窗口 = TAIL_FLUSH_SECONDS
             减去已观测静音时长（端点自动结束前已静音 ≥1.2s，折减为 0 不空等）；
          2) 排空队列残余块直接补喂 ASR（状态仍 LISTENING，与 worker 并发
             消费安全：Queue.get 原子、feed 内部有锁）。
        """
        if self._get_state() != STATE_LISTENING:
            return
        self._stopping = True   # 抑制冲刷窗口内 worker 上抛 partial_text（防字幕残留）
        wait = self.TAIL_FLUSH_SECONDS - self._silence_s
        if wait > 0:
            time.sleep(wait)   # 睡眠期间 worker 继续按 LISTENING 消费在途音频
        if not self._asr:
            return
        n = 0
        while True:
            try:
                block = self._audio_q.get_nowait()
            except queue.Empty:
                break
            try:
                self._asr.feed(block)
                self._track_pause(block)
                n += 1
            except Exception as e:
                print(f"[engine] 尾部补喂失败: {e}")
        if wait > 0 or n:
            print(f"[engine] 尾部冲刷: 等待 {max(wait, 0):.2f}s, 补喂 {n} 块"
                  f"（已静音 {self._silence_s:.2f}s）")

    def _stop_listening(self, discard=False):
        """结束听写。discard=True 时只识别不注入（声纹验证未通过 → 丢弃本次）。

        2026-11-24 并行声纹方案：验证不通过时丢弃已识别内容（不注入目标窗口）。
        """
        if self._get_state() != STATE_LISTENING:
            return
        # 关键顺序：先冲刷在途尾部音频，再切 IDLE。反了就会把最后一个字的
        # 音频分流去 KWS 丢弃（见 _flush_tail_audio docstring）。
        self._flush_tail_audio()
        self._set_state(STATE_IDLE)
        # 重置唤醒静音门控（2026-12-31）：上次听写/验证残留的静音累积与新鲜度
        # 会污染下次空闲唤醒判定（如上次结束在连续背景音频中 → _wake_was_silent
        # 为 False、fresh 残留 → 下次误触发）。回到 IDLE 统一复位。
        self._wake_silence_s = 0.0
        self._wake_silence_ok = False
        self._wake_was_silent = True
        self._wake_utterance_fresh = False
        self._wake_grace_until = 0.0   # 2027-01-01：结束听写清除唤醒宽限期
        self._wake_grace_logged = False
        # 跨句空格：记录"本次结束时是否处于停顿"，供下一次听写开头补空格。
        # 触发条件：结束时已有 ≥0.5s 静音（端点自动结束/说完停顿后松手）。
        self._carry_space = bool(self._pending_pause) or (
            self._silence_s >= self.PAUSE_SPACE_SECONDS)
        self._last_stop_ts = time.time()
        self._insert_space = False   # 结尾不插入多余空格
        final = ""
        try:
            final = self._asr.finish()
        except Exception as e:
            self.error.emit(f"识别结束异常: {e}")
        if self.cfg.overlay_enabled:
            self.overlay.show_idle()   # 听写结束回到常驻话筒胶囊（不隐藏）
        if final and not discard:
            # 先删句尾幻觉字母，再补标点（否则 punct 会把"。"加在幻觉字母后面，
            # 令 strip 匹配不到——"…的 V。" 的 V 被句号挡住，漏网注入成裸 v）。
            final = strip_hallucinated_tail(final)
            # 同音字白名单纠错：同音时优先用白名单里的写法（等长替换，不影响
            # 实时增量注入的前缀对齐）。放在标点恢复之前，避免标点模型先切词。
            final = self._whitelist_fix(final)
            # 标点恢复：ASR 无标点，先补逗号/句号/问号（不可用时原样）。
            # 流式输出下也应用：_inject 用最长公共前缀裁剪 + 回退多余字符，
            # 能正确处理"已实时注入无标点文本 + final 带标点"的差异——句尾
            # 标点直接追加，句中标点先回退再重打，均不重复不错位。
            # 2026-12-28 修复：自动标点在流式输出下完全无效（原条件
            # not live_inject 整段跳过，用户开「流式输出」后标点不生效）。
            pn = getattr(self, "_punct", None)
            if pn and pn.loaded:
                final = pn.add(final)
            # 语义分类：命中命令意图则执行命令，否则正常注入
            if not self._handle_semantic(final):
                self._inject(final)
            else:
                self._live_injected = ""   # 语义命令不经过 _inject，需手动清空进度
                self._screen_text = ""
        elif final:
            print(f"[engine] 丢弃本次听写（声纹未通过）: {final!r}")
        self.state_changed.emit(self.state)
        self.subtitle.set_text("")   # 结束听写清空字幕
        if not discard:
            _hits = getattr(self, "_wl_log", None) or []
            _hit_txt = "".join(f"[{o}→{w}]" for w, o in _hits)
            print(f"[engine] 结束听写，注入: {final!r}"
                  + (f" 白名单命中: {_hit_txt}" if _hit_txt else ""))

    def apply_whitelist_settings(self):
        """把白名单相关配置同步到词表（声调一致 / 同音候选取舍规则）。"""
        try:
            from . import whitelist as _wl
            _wl.WHITELIST.set_tone(bool(self.cfg.whitelist_tone_match))
            _wl.WHITELIST.set_cand_mode(self.cfg.whitelist_cand_mode or "recency")
        except Exception as e:
            print(f"[engine] 白名单设置同步失败: {e}")

    def _whitelist_fix(self, text: str) -> str:
        """同音字白名单纠错（同音时优先用白名单里的写法）。

        白名单为空 / pypinyin 缺失 / 未勾选 → 原样返回，不影响识别。
        命中会记进 _wl_log 供日志核对（"冲薪→重新"）。
        """
        if not text or not self.cfg.whitelist_enabled:
            return text
        from . import whitelist as _wl
        if not _wl.HAS_PINYIN or len(_wl.WHITELIST) == 0:
            return text
        try:
            fixed = _wl.correct_text(text, getattr(self, "_wl_log", None))
        except Exception as e:
            print(f"[engine] 白名单纠错失败: {e}")
            return text
        if fixed != text:
            print(f"[engine] 白名单同音纠错: {text!r} -> {fixed!r}")
        return fixed

    def _handle_semantic(self, text):
        """语义分类（bge）：命中命令意图执行并返回 True；普通文本返回 False。"""
        sem = getattr(self, "_semantic", None)
        if not (sem and sem.loaded):
            return False
        intent, score = sem.classify(text)
        if not intent:
            return False
        print(f"[engine] 语义命令: {intent!r} ({score:.2f})")
        if intent == "取消":
            self.final_text.emit("")            # 丢弃本次听写
        elif intent == "删除":
            inject.inject_backspace()
            self.final_text.emit("[删除]")
        elif intent in ("换行", "回车"):
            inject.inject_enter()
            self.final_text.emit("[回车]")
        elif intent == "空格":
            inject.inject_space()
            self.final_text.emit("[空格]")
        else:                                    # 发送
            self._inject(text)
        return True

    def _inject(self, text):
        try:
            # 折叠模型病理性重复（同 _on_live_inject）：抑制 ASR 流式模型的重复/幻觉，
            # 避免"撰写的文字中"xN 被忠实注入成大量重复词。
            text = collapse_repeats(text)
            # 删句尾孤立拉丁字母（双语模型弱信号句尾幻觉 "的v"/"原因的 V"）。
            text = strip_hallucinated_tail(text)
            # 全角→半角 + 英文小写（防模型/其他来源输出全角英文；ASR 层已做，这里兜底）
            text = asr.normalize_english_case(text)
            # 2026-11-26 修复「继续转写把前面正确内容清空」：
            # 原逻辑在新一次听写注入前退格删除上次注入的文本（跨次回退=替换语义），
            # 但实时注入是**追加**的（屏幕 = 上次内容 + 本次新增），按"上次注入
            # 长度"删末尾字符会误删本次新注入内容 → 前面正确内容被清除。
            # 用户期望「继续转写 = 追加」：不再跨次回退，实时注入自然追加，
            # 跨句分隔空格由 _insert_space 处理（见 _start_listening）。
            # _last_inject_text / _last_inject_window 仅作记录，不再驱动回退。
            # 实时增量注入：结束只补剩余未注入部分（不重复已实时注入的）。
            # 原逻辑在 final 与已实时注入文本不是"前缀扩展"关系时兜底全量注入，
            # 会把已实时注入的部分重复注入一遍 → 用户口述一遍却打出大量重复词
            # （"这仍然是 这仍然是"、"重大 重大"）。改为最长公共前缀裁剪：
            # 只注入 final 中超出公共前缀的新增尾部；final 被 ASR 改写/回退时
            # 也绝不重放已注入前缀，避免重复。
            if self.cfg.live_inject and self._live_injected:
                common = 0
                for a, b in zip(text, self._live_injected):
                    if a == b:
                        common += 1
                    else:
                        break
                # 已上屏但最终结果不认可的字符（ASR 中间状态吐出的孤立字母
                # v/A/C 实时注入后又被模型修正掉）→ 退格删除，否则永久留在屏幕上。
                # 用 _live_injected（纯 ASR 文本）而非 _screen_text：后者含跨句
                # 主动补的前导空格，那在句首 backspace 删不到，会令前缀错位。
                # _live_injected 全部是本程序注入的，回退安全。
                extra = len(self._live_injected) - common
                if extra > 0:
                    print(f"[engine] 回退多余 {extra} 字符: "
                          f"已注入={self._live_injected!r} 最终={text!r} "
                          f"实际上屏={self._screen_text!r}")
                    for _ in range(extra):
                        inject.inject_backspace()
                        time.sleep(0.01)   # 退格间隔，防个别应用漏收（2026-11-21 0.03→0.01 提速）
                delta = text[common:]
            else:
                delta = text
            self._live_injected = ""   # 本次听写结束，清空进度
            self._screen_text = ""
            if delta:
                inject.inject_text(delta, method=self.cfg.inject_method)
                # 记录本次实际注入的文本和目标窗口（供下次听写前回退）
                self._last_inject_text = delta
                try:
                    self._last_inject_window = inject.capture_focus()
                except Exception:
                    self._last_inject_window = None
            if self.cfg.inject_enter_on_finish:
                inject.inject_enter()
            # 语音播报：识别内容朗读（勾选后生效，后台线程，不阻塞）
            if self.cfg.voice_feedback:
                try:
                    from . import tts
                    tts.speak(text)
                except Exception:
                    pass
            self.final_text.emit(text)
        except Exception as e:
            self.error.emit(f"注入失败: {e}")

# -*- coding: utf-8 -*-
"""流式 ASR：封装 sherpa-onnx OnlineRecognizer（bilingual zh-en）。

不做线程——由 engine 的 AudioWorker 线程统一 feed + decode。
每次听写会话 begin() 创建独立 OnlineStream，finish() 释放。
"""
import re
import threading

import numpy as np
from pathlib import Path

import sherpa_onnx as s

from . import paths
from .config import Config

# 中英双语模型的 BPE tokens 是英文大写（tokens.txt: THE/AND/WHAT/THIS/...），
# 因此识别出的英文必然全大写（如 "NOTE 14"、"OPENCODE"、"NODE"）。
# ASR 无法还原原始大小写，统一把英文转小写（"NOTE 14" -> "note 14"）。
# 用户要求：所有英文都转成英文的**半角小写**（见 normalize_english_case）。
_ENGLISH_WORD = re.compile(r"[A-Za-z][A-Za-z']*")


def normalize_english_case(text: str) -> str:
    """规范化英文输出：全角 → 半角，并统一为小写。

    用户反馈「转写时把英文写成了全角」：
      1) 全角英文字母/数字（U+FF10-FF19 ０-９、U+FF21-FF3A Ａ-Ｚ、
         U+FF41-FF5A ａ-ｚ）→ 半角；
      2) 全角空格（U+3000）→ 半角空格；
      3) 英文统一转小写（模型 BPE 常输出全大写 THE/AND；全角英文转半角后
         也常为全大写；用户要求所有英文半角小写）。
    全角中文标点（，：；！？等，U+FF01-FF0F/FF1A-FF20/FF3B-FF40/FF5B-FF5E）
    保持不变——它们是正常中文标点，不属于「英文」；中文字符不受影响
    （str.lower() 只影响大小写敏感字符）。
    """
    # 1) 全角英文字母/数字/空格 → 半角（逐字符；全角中文标点保留）
    out = []
    for ch in text:
        cp = ord(ch)
        if cp == 0x3000:
            out.append(" ")
        elif 0xFF10 <= cp <= 0xFF19:      # ０-９
            out.append(chr(cp - 0xFEE0))
        elif 0xFF21 <= cp <= 0xFF3A:      # Ａ-Ｚ
            out.append(chr(cp - 0xFEE0))
        elif 0xFF41 <= cp <= 0xFF5A:      # ａ-ｚ
            out.append(chr(cp - 0xFEE0))
        else:
            out.append(ch)
    text = "".join(out)
    # 2) 英文统一小写（用户要求所有英文小写；中文/数字/其他文字不受影响）
    return text.lower()


# 中文数字（单字）→ 阿拉伯数字；用于"用户逐个念出代码"场景（如 m a x 九八幺四）。
# 含 幺(1)/两/俩(2) 等口语数字，及 壹贰叁肆伍陆柒捌玖（大写金额）。
_CN_DIGIT = {
    "零": "0", "〇": "0", "○": "0", "一": "1", "幺": "1", "壹": "1",
    "二": "2", "两": "2", "俩": "2", "贰": "2", "三": "3", "叁": "3",
    "四": "4", "肆": "4", "五": "5", "伍": "5", "六": "6", "陆": "6",
    "七": "7", "柒": "7", "八": "8", "捌": "8", "九": "9", "玖": "9",
}
# 只含"数字单字"（不含百/十/千/万 位权字，避免误伤"二十/一百二十"）。
_CN_NUM_CHARS = "零〇○一二三四五六七八九幺两俩壹贰叁肆伍陆柒捌玖"


def compact_spelled_tokens(text: str) -> str:
    """合并用户逐个念出的字母/数字代码：'m a x 九八幺四' → 'max9814'。

    模型对逐个念出的字母常输出带空格（'M A X'）或误听为单词（'NAX'），
    对数字常输出中文（'九八幺四'）。用户希望合并成紧凑代码（max9814）。

    关键区分：只对**来自中文数字**的段做紧凑（'九八幺四'→9814 后，其前的
    字母段紧贴它），而直接说阿拉伯数字（如 'abc 123' / 'note 14'，非代码
    场景）**保留原空格**——满足用户此前"note 14 / abc 123 保留半角小写"的
    要求。规则：
      1) 连续≥2个中文数字单字 → 阿拉伯数字（'九八幺四'→'9814'；不含百/十
         等位权字，'二十'/'一百二十'不误转）；
      2) 单个字母序列（'m a x'，字母间有空格，逐个念出）→ 去空格合并
         （'max'）；
      3a) 拼读字母段(来自步骤2) + 紧跟数字 → 去空格（'max 9814'→'max9814'，
          'm a x 9814' 无论数字是否中文都紧凑——字母逐个念本身即代码信号）；
      3b) 短字母词(2-4)紧跟**中文数字转来的**数字段(≥2位) → 去空格
          （'NAX 九八幺四'→'NAX9814' 误听/无空格字母也处理）。
    'note 14'（阿拉伯 14，'note'非拼读）不触发。
    """
    cn_nums = []

    def conv(m):
        s = "".join(_CN_DIGIT[c] for c in m.group(0))
        cn_nums.append(s)
        return s

    # 1) 中文数字连续段 → 阿拉伯数字（记录转来的段）
    text = re.sub("[%s]{2,}" % _CN_NUM_CHARS, conv, text)
    # 2) 单个字母序列（逐个念出）→ 去空格合并，记录拼读段
    spelled = []

    def merge(m):
        s = m.group(1).replace(" ", "")
        spelled.append(s)
        return s

    text = re.sub(r"(?<![A-Za-z])([A-Za-z](?: [A-Za-z])+)(?![A-Za-z])",
                  merge, text)
    # 3a) 拼读字母段 + 紧跟数字 → 去空格（代码信号，如 max 9814 → max9814）
    for s in spelled:
        text = re.sub(re.escape(s) + r" *(?=\d)", s, text)
    # 3b) 短字母词(2-4)紧跟"中文数字转来的"数字段(≥2位) → 去空格
    for s in cn_nums:
        if len(s) >= 2:
            text = re.sub(
                r"(?<![A-Za-z])([A-Za-z]{2,4}) (?=" + re.escape(s) + r"(?!\d))",
                r"\1", text)
    return text


def is_spelled_code(text: str) -> bool:
    """判断是否为"拼读代码"形态（用户逐个念字母/数字的代码，如 m a x 九八幺四）。

    拼读代码的特征：
      1) ≥3 个单字母连续且以空格分隔（'m a x' / 'M A X'）——逐个念字母；
      2) ≥2 个连续中文数字单字（'九八幺四' / '二零二四'）——逐个念数字。

    命中说明用户是在念一段代码（如 max9814），ASR 会逐步吐出带空格的字母
    和中文数字，**实时改写（compact）会让前后 partial 前缀失配**，触发注入层
    「回退多余字符」（退格+重打）→ 感知延迟 + 视觉跳动。对这类文本，实时阶段
    不输出/不注入，等 finish 一次性注入 compact 后的最终结果（over 立即终止）。

    正常文本（'请试试这个' / 'I have 5 apples' / 'note 14'）不命中：'I h'
    仅 2 个单字母（<3）不判拼读；'星期二'/'一百二十' 中文数字不相邻或含位权字
    不判。'max9814'（模型已紧凑输出）也无拼读特征，正常实时注入。
    """
    if re.search(r"[A-Za-z](?: [A-Za-z]){2,}", text):
        return True
    if re.search("[%s]{2,}" % _CN_NUM_CHARS, text):
        return True
    return False


# 汉字（含扩展A）。用于 strip_cjk_boundary_spaces 判定"中文"。
_CJK_HAN = "\u4e00-\u9fff\u3400-\u4dbf"


def strip_cjk_boundary_spaces(text: str) -> str:
    """中英混合：去掉**汉字与英文/数字之间**的空格。

    用户反馈「中英文混合输入时，英文的前后不要加空格」。模型（中英双语）常把
    英文/数字与相邻中文用空格隔开（'到 OVER 时' / '这个 max9814 很好'），
    用户希望英文/数字**紧贴**中文（'到over时' / '这个max9814很好'）——符合
    中英混排规范（中文与英文/数字间不留空格）。

    只处理 **汉字 ↔ 英文/数字** 边界，不影响：
      - 英文词间空格（'hello world' 保留）；
      - 英文与数字间空格（'note 14' / 'abc 123' 保留，用户此前明确要求）；
      - 全角标点（'，' 等）不处理（避免误伤标点排版）。
    必须在 compact_spelled_tokens **之后**调用（拼读代码处理依赖空格分隔）。
    """
    # 汉字 + 空格 + 英文/数字 → 去空格（'到 OVER' → '到OVER'）
    text = re.sub(r"([%s]) (?=[A-Za-z0-9])" % _CJK_HAN, r"\1", text)
    # 英文/数字 + 空格 + 汉字 → 去空格（'OVER 时' → 'OVER时'）
    text = re.sub(r"([A-Za-z0-9]) (?=[%s])" % _CJK_HAN, r"\1", text)
    return text


# 口述 QQ 邮箱 → 标准邮箱。用户要求：转写时把「qq号是1044290艾特qq点com」
# 正确写成「1044290@qq.com」。模型输出常见变体：
#   - 前缀：qq号是 / QQ号是 / qq是 / QQ是（大小写不定）
#   - 数字：可能带空格（逐个念）或已被 compact_spelled_tokens 转成阿拉伯
#   - 「艾特」：艾特 / @ / at（大小写不定）
#   - 「qq」：qq / QQ
#   - 「点」：点 / . / dot
#   - 「com」：com / COM
# 只替换完整「qq号是 数字 艾特qq点com」短语，普通提及 qq号（无邮箱后缀）不受影响。
_QQ_EMAIL_RE = re.compile(
    r"(?:qq|QQ)号?是\s*(\d[\d\s]*?)\s*(?:艾特|@|at)\s*qq\s*(?:点|dot|\.)\s*com",
    re.IGNORECASE,
)


def normalize_qq_email(text: str) -> str:
    """口述 QQ 邮箱 → 标准邮箱：'qq号是1044290艾特qq点com' → '1044290@qq.com'。

    覆盖模型对「艾特/@/at」「点/./dot」「qq/QQ」「数字带空格」的常见输出变体；
    仅改写完整邮箱短语，不触碰普通提及 qq号 的句子（无邮箱后缀则不匹配）。
    必须在 compact_spelled_tokens 之后调用（数字可能以中文数字念出，先转阿拉伯）。
    """
    def repl(m):
        num = re.sub(r"\s+", "", m.group(1))
        return f"{num}@qq.com"
    return _QQ_EMAIL_RE.sub(repl, text)


# 已知英文误听词典（2026-11-23 用户报障：说 "vt" 被识别成 "zt" / "v key"）。
# 双语模型对快速连读的短字母串不稳：发音清晰时输出 "V T"，由
# compact_spelled_tokens 合并成 "vt"（正确路径）；连读快了则吐出 "ZT"、
# "V KEY" 这类 compact 合并不了的形态 → 本词典兜底纠正。
# 键=误听形态（整词匹配），值=正确词。新增误听直接往这里加一行即可。
_COMMON_EN_TYPOS = {
    "zt": "vt",
    "v key": "vt",
    "vkey": "vt",
}


def fix_common_english_typos(text: str) -> str:
    """纠正已知英文误听（词典式整词匹配，不碰子串，避免误伤其它词）。

    调用位置：必须在 normalize_english_case（英文转小写）与
    compact_spelled_tokens **之后**——
      1) 词典键是小写形态（"ZT" 已被转成 "zt"）；
      2) 逐个念的 "z t" 会被 compact 合并成 "zt"，之后才轮到本函数纠正。
    实时（decode_pending）与结束（finish）两条链都要调，保证前缀对齐，
    否则实时上屏 "zt"、结束改 "vt" 会触发注入层回退重打。
    """
    if not text:
        return text
    for wrong, right in _COMMON_EN_TYPOS.items():
        text = re.sub(
            r"(?<![A-Za-z])" + re.escape(wrong) + r"(?![A-Za-z])",
            right, text, flags=re.IGNORECASE)
    return text


class StreamAsr:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        p = paths.asr_paths(self.cfg.asr_model or None, self.cfg.asr_accurate,
                            bilingual=self.cfg.bilingual)
        self.recognizer = s.OnlineRecognizer.from_transducer(
            tokens=p["tokens"],
            encoder=p["encoder"],
            decoder=p["decoder"],
            joiner=p["joiner"],
            bpe_vocab=p.get("bpe_vocab", ""),
            num_threads=cfg.asr_num_threads,
            sample_rate=cfg.sample_rate,
            feature_dim=80,
            # modified_beam_search：部分结果更平滑稳定，避免 greedy 下部分结果
            # 抖动产生"重复字"（如"我已经 我已经""在在"）被实时注入无法回滚。
            # 实测（2026-11-16）：greedy 部分结果会先出"我已经"再抖成"我已经我已经"。
            decoding_method="modified_beam_search",
            enable_endpoint_detection=cfg.asr_enable_endpoint,
            rule1_min_trailing_silence=cfg.asr_rule1,
            rule2_min_trailing_silence=cfg.asr_rule2,
            rule3_min_utterance_length=cfg.asr_rule3,
            provider="cpu",
        )
        print(f"[asr] 加载模型: {Path(p['encoder']).parent.name}/"
              f"{Path(p['encoder']).name} (bilingual={bool(self.cfg.bilingual)})")
        self._stream = None
        # sherpa-onnx 的 recognizer/stream **非线程安全**：本类的调用方分处两线程
        # （begin/finish 在 Qt 主线程，feed/decode_pending 在 AudioWorker 线程），
        # 并发进 C++ 解码同一对象会访问冲突 0xc0000005，进程直接崩溃（无 Python
        # 异常，表现为"程序有时自动退出"）。所有入口统一走这把可重入锁。
        # engine 里直接摸 recognizer 的地方（wake_stream 的 create/reset/decode）
        # 也必须持有同一把锁。
        self.lock = threading.RLock()

    def begin(self):
        with self.lock:
            self._stream = self.recognizer.create_stream()
            self._dump = []   # 诊断：收集本次听写全部音频，finish 时转储 wav

    def feed(self, audio: np.ndarray):
        if self._stream is None or audio.size == 0:
            return
        with self.lock:
            if self._stream is None:   # 锁内复查：可能已被 finish() 置空
                return
            self._stream.accept_waveform(self.cfg.sample_rate,
                                         audio.astype(np.float32))
            try:
                self._dump.append(audio.copy())
            except Exception:
                pass

    def decode_pending(self):
        """解码待处理块，返回 (has_any, latest_text, is_final, spelled)。

        is_final 用 sherpa-onnx 的 is_endpoint(stream) 判定（端点检测：
        用户停顿 rule2≈1.2s / 达最长句长 rule3 → True）。
        spelled：是否为"拼读代码"（m a x 九八幺四）。拼读代码在实时阶段
        只做**字幕反馈**（返回 compact 后的文本供显示），但**不注入目标 app**
        （见 _drain_decode：spelled 时跳过 live_inject），等 finish 一次性注入，
        避免实时改写导致的"回退多余字符"（退格+重打）延迟和跳动。
        """
        if self._stream is None:
            return False, "", False, False
        has = False
        text = ""
        is_final = False
        spelled = False
        with self.lock:
            if self._stream is None:   # 锁内复查：可能已被 finish() 置空
                return False, "", False, False
            while self.recognizer.is_ready(self._stream):
                self.recognizer.decode_stream(self._stream)
                has = True
            if has:
                r = self.recognizer.get_result_all(self._stream)
                text = r.text.strip()
                # 端点检测（sherpa-onnx 正确接口）；已到端点→自动结束听写并注入
                try:
                    is_final = bool(self.recognizer.is_endpoint(self._stream))
                except Exception:
                    is_final = False
        if has:
            raw = text   # 原始模型输出（拼读代码判定用，需在改写前）
            # 双语模型英文输出全大写 → 归一为小写（见 normalize_english_case）
            # 放在锁外：纯字符串处理，没必要占着锁
            text = normalize_english_case(raw)
            # 非拼读文本也做 compact（如模型已输出的 max9814 保持原样）
            text = compact_spelled_tokens(text)
            # 中英混合：英文/数字与相邻中文间不留空格（'到 OVER 时'→'到over时'）
            text = strip_cjk_boundary_spaces(text)
            # 口述 QQ 邮箱 → 标准邮箱（'qq号是1044290艾特qq点com'→'1044290@qq.com'）
            text = normalize_qq_email(text)
            # 已知英文误听纠正（说 "vt" 被听成 "zt"/"v key"；须在小写化与 compact 之后）
            text = fix_common_english_typos(text)
            spelled = is_spelled_code(raw)
        return has, text, is_final, spelled

    def finish(self):
        """结束听写：补尾部静音、取最终结果。返回最终文本。"""
        if self._stream is None:
            return ""
        sr = self.cfg.sample_rate
        # 尾静音需盖住最大解码块：中英双语 x-asr 模型是 960ms 大块流式。
        # 实测（2026-11-20，真实"请试试这个"丢失音频离线复现）：1.5s 静音
        # 只让解码器吐出 1 块（finish_dec=1），尾字（最后一块的部分假设）
        # 未提交 → 末尾字符被吞；≥2.5s 才能把最后一块完整解码出来（尾字出现），
        # 取 3.0s 留余量。喂静音是本地即时解码，不会让用户多等真实时间。
        # 秒数由用户界面配置（tail_silence_seconds，权衡尾字保真 vs 速度）。
        TAIL_SILENCE_SECONDS = float(self.cfg.tail_silence_seconds)
        with self.lock:
            if self._stream is None:
                return ""
            try:
                self._stream.accept_waveform(
                    sr, np.zeros(int(TAIL_SILENCE_SECONDS * sr), dtype=np.float32))
                n_dec = 0
                while self.recognizer.is_ready(self._stream):
                    self.recognizer.decode_stream(self._stream)
                    n_dec += 1
                # 显式标记输入结束（关键）：sherpa-onnx 流式解码器在调用
                # input_finished() 之前，不会提交最后一块缓冲的假设（末尾字符）。
                # 漏掉它 → 解码器一直等"更多音频"来确认末尾字，但流已结束，
                # 于是最后一个字（如"请试试这个"的"个"）永远不被提交 → 尾字被吞。
                # 调用后解码器冲刷剩余缓冲音频并标记输入完成，尾字才会进 final。
                self._stream.input_finished()
                while self.recognizer.is_ready(self._stream):
                    self.recognizer.decode_stream(self._stream)
                    n_dec += 1
                final = self.recognizer.get_result_all(self._stream).text.strip()
            finally:
                self._stream = None   # 先置空再解锁，避免他线程拿到半死流
        # 诊断：转储本次听写音频到 wav（供离线分析尾字是否被模型/喂入吞掉）
        try:
            self._dump_wav(sr)
        except Exception as e:
            print(f"[asr] dump_wav 失败: {e}")
        print(f"[asr] finish: 解码块数={n_dec} final={final!r}")
        # 双语模型英文输出全大写 → 归一为小写（见 normalize_english_case）
        final = normalize_english_case(final)
        # 用户逐个念出的字母/数字代码（m a x 九八幺四 → max9814）
        final = compact_spelled_tokens(final)
        # 中英混合：英文/数字与相邻中文间不留空格（'到 OVER 时'→'到over时'）
        final = strip_cjk_boundary_spaces(final)
        # 口述 QQ 邮箱 → 标准邮箱（'qq号是1044290艾特qq点com'→'1044290@qq.com'）
        final = normalize_qq_email(final)
        # 已知英文误听纠正（与实时链同步，保证 live_inject 前缀对齐）
        final = fix_common_english_typos(final)
        return final

    def _dump_wav(self, sr):
        """把本次听写喂入 ASR 的全部音频写成一个 wav（覆盖，每次会话一份）。"""
        if not getattr(self, "_dump", None):
            return
        try:
            import wave
            from pathlib import Path
            import time
            audio = np.concatenate(self._dump).astype(np.float32)
            # 16-bit PCM
            pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype(np.int16)
            d = Path(r"D:\VoiceType_Data\logs")
            d.mkdir(parents=True, exist_ok=True)
            # 时间戳副本（微秒级唯一，永不覆盖），供离线分析尾字丢在哪一层
            ts = time.strftime("%Y%m%d_%H%M%S") + f"_{int(time.time() * 1e6) % 1000000:06d}"
            out = d / f"vt_tail_{ts}.wav"
            with wave.open(str(out), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(pcm.tobytes())
            print(f"[asr] 转储音频: {out} ({len(audio)/sr:.2f}s)")
        except Exception as e:
            print(f"[asr] _dump_wav 内部: {e}")

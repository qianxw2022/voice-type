# -*- coding: utf-8 -*-
"""同音字白名单（活的词表：可随时增删，用户数据目录 vt_whitelist.json）。

背景：所有语音输入法都有同音字误识的共性问题（「重新」→「冲薪」、「在」→「再」）。
本模块用**同音优先**规则兜底：只要 ASR 文本里出现与白名单词**同音**的字，就换成
白名单里的写法（长词优先；同长度多个候选时，取结果更靠前者）。

匹配口径
  - 拼音**按字对齐**：逐字取拼音，而不是整串切词。这样 "iPhone 16 Pro 你好" 里的
    英文/数字按字面参与比较，不会被 pypinyin 归成一个 token 而对不上。
  - 多音字取**所有读音**的笛卡尔积（限 32 种）：「重新」= chong/xin 或 zhong/xin，
    故「冲薪」「重新」都能对上，任一读音序列与文本对齐即命中。
  - 声调默认忽略（用户可在设置里开「声调一致」改为带调号精确匹配）。
  - 只在连续中日韩文字区间内纠错；标点/空格/英文/数字原样保留。

文件存储（用户数据目录，重装软件/系统都保留）
  {USER_DIR}/vt_whitelist.json
  {"v": 1, "words": {"重新": {"t": "2026-11-24 14:05", "s": "手动添加"}}}
  t = 加入时间（同长度多候选时"后加入优先"），s = 来源说明。

线程：UI 线程增删（写盘加锁），识别工作线程每次纠错取快照（无锁读；
dict/list 赋值在 CPython 下原子，索引重建整体替换 _idx）。
"""
import json
import os
import re
import string
import threading
import time
from pathlib import Path

from . import paths

# 同音候选展开上限（多音字笛卡尔积）：超出说明该词多音组合爆炸，放弃
_MAX_PHONEMICS = 32
# 单段最长纠错长度（超出直接原样返回，防病态长文本指数级展开）
_MAX_SEG_CHARS = 240
# 拼音 key 分隔符：ASCII 0x1F（文件分隔符），中文与拼音里不会出现
_SEP = "\x1f"

try:
    from pypinyin import lazy_pinyin, pinyin
    try:
        from pypinyin import Style                     # 0.5x 新布局（顶层）
    except Exception:
        from pypinyin.pinyin import Style              # 0.4x 旧布局
    HAS_PINYIN = True
except Exception:                                    # 依赖缺失 → 功能整体退化
    lazy_pinyin = None
    pinyin = None
    Style = None
    HAS_PINYIN = False

# 导入（从 txt 粘贴）时的清洗：去掉「2026-11-24 14:05」「(手动添加)」等尾巴
_TS_RE = re.compile(r"\s+\d{4}[-/]\d{1,2}[-/]\d{1,2}.*$")
_SRC_RE = re.compile(r"[\(（][^\)）]*[\)）]\s*$")
_BAD_CHARS = set(string.punctuation + "，。；：？！、（）《》「」【】“”‘’…—·\t")

# 连续中日韩文字区间（纠错只在区间内进行）
_CJK_RUN_RE = re.compile(
    r"[\u3040-\u30FF\u31F0-\u31FF\u4E00-\u9FFF\uF900-\uFAFF]+")


# ---- 拼音工具 ----
def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF
            or 0xF900 <= o <= 0xFAFF)


def char_readings(ch: str, tone: bool = False):
    """单字的全部读音（多音字全部取，保序去重）；非中文 → 自身小写。

    tone=True 用带调号拼音（Style.TONE），False 用无声调拼音（Style.NORMAL）。
    """
    if not HAS_PINYIN:
        return (ch.lower(),)
    if not _is_cjk(ch):
        return (ch.lower(),)
    try:
        seq = pinyin(ch, style=Style.TONE if tone else Style.NORMAL,
                     heteronym=True)
        out = []
        for row in seq:
            out.extend(row)
        out = tuple(dict.fromkeys(out))
        if out:
            return out
    except Exception:
        pass
    try:                                        # 兜底：单读音
        seq = lazy_pinyin(ch, style=Style.TONE if tone else Style.NORMAL)
        return tuple(dict.fromkeys(seq)) or (ch.lower(),)
    except Exception:
        return (ch.lower(),)


def phonetics(word: str, tone: bool = False):
    """词的所有拼音序列（多音字笛卡尔积，上限 _MAX_PHONEMICS），空串表示放弃。

    每个序列是「逐字拼音用 _SEP 连接」，从左到右与字的顺序一致：
    「重新」= 'zhong' + _SEP + 'xin'。文本侧 _all_keys 用同一拼法。
    """
    if not HAS_PINYIN:
        return ()
    seqs = [""]
    for ch in word:
        opts = char_readings(ch, tone)
        seqs = [f"{k}{_SEP}{p}" if k else p for k in seqs for p in opts]
        if len(seqs) > _MAX_PHONEMICS:
            return ()
    return tuple(seqs)


def pinyin_str(word: str, tone: bool = False) -> str:
    """词的首选拼音串（UI 展示用）：多音字取第一个读音。"""
    if not HAS_PINYIN:
        return ""
    style = Style.TONE if tone else Style.NORMAL
    out = []
    for ch in word:
        if _is_cjk(ch):
            try:
                seq = lazy_pinyin(ch, style=style)
                out.append(seq[0] if seq else ch)
            except Exception:
                out.append(ch)
        else:
            out.append(ch)
    return "".join(out)


def is_cjk_run(text: str):
    """返回 [(起, 止), ...]：text 中连续中日韩文字区间。"""
    return [m.span() for m in _CJK_RUN_RE.finditer(text or "")]


# ---- 白名单管理 ----
class Whitelist:
    """白名单词表（加锁持久化 + 拼音索引）。"""

    def __init__(self, path=None):
        self.path = Path(path or paths.WHITELIST_PATH)
        self.entries = {}                # word -> {"t": str, "s": str}
        self.tone = False                # 声调一致（Config.whitelist_tone_match）
        # 同长度同音候选（如 在/再、重/从）的取舍：
        #   "recency"（默认）后加入白名单的优先；"lexicographic" 按字符排序靠后优先
        self.cand_mode = "recency"
        self._lock = threading.Lock()    # 写盘/索引互斥
        self._idx = {}                   # key -> [(长度, 加入序号, 词), ...]
        self._order = []                # 加入顺序（同长时后加入优先）
        self._loaded = False
        self.load()

    # ---- 持久化 ----
    def _read_file(self):
        """返回 (words_dict, err)。文件缺失 → ({}, "")，损坏 → ({}, 说明)。"""
        if not self.path.exists():
            return {}, ""
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            words = data.get("words", {}) if isinstance(data, dict) else {}
            if not isinstance(words, dict):
                return {}, "文件结构异常"
            clean = {}
            for k, v in words.items():
                w = str(k).strip()
                if not w or any(c in _BAD_CHARS for c in w):
                    continue
                clean[w] = v if isinstance(v, dict) else {}
            return clean, ""
        except Exception as e:
            # 损坏时保留现场（备份一份），不覆盖用户数据
            try:
                import shutil
                bak = self.path.with_name(self.path.name + ".bak")
                if not bak.exists():
                    shutil.copy2(self.path, bak)
            except Exception:
                pass
            return {}, str(e)

    def _write_file(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "words": self.entries}, f,
                      ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def load(self):
        """(重)载入文件并重建索引。幂等。"""
        words, err = self._read_file()
        with self._lock:
            self.entries = words
            self._order = list(words.keys())
            self._build_index_locked()
            self._loaded = True
        if err:
            print(f"[whitelist] 读取失败（已备份 .bak）: {err}")
        print(f"[whitelist] 白名单就绪：{len(self.entries)} 词"
              + ("" if HAS_PINYIN else "（pypinyin 缺失，同音匹配不可用）"))
        return len(self.entries)

    def _build_index_locked(self):
        """重建 key → 候选列表（长度降序 → 加入顺序倒序）。"""
        cand = {}
        for i, w in enumerate(self._order):
            for key in phonetics(w, self.tone):
                cand.setdefault(key, []).append((len(w), i, w))
        self._idx = {
            k: sorted(v, key=lambda t: (-t[0], -t[1]))
            for k, v in cand.items()
        }

    # ---- 增删 ----
    def add(self, word: str, source: str = "手动添加") -> bool:
        """加入词（已存在则忽略）。返回 True=有变化。"""
        w = str(word or "").strip()
        if not w or any(c in _BAD_CHARS for c in w):
            return False
        with self._lock:
            if w in self.entries:
                return False
            self.entries[w] = {
                "t": time.strftime("%Y-%m-%d %H:%M"), "s": source or "手动添加"}
            self._order.append(w)
            self._build_index_locked()
            self._write_file()
        print(f"[whitelist] 新增: {w}")
        return True

    def add_many(self, words, source: str = "批量导入") -> int:
        """批量加入，返回新增个数。"""
        n = 0
        for w in words:
            if self.add(w, source):
                n += 1
        return n

    def remove(self, word: str) -> bool:
        """删除词。返回 True=有变化。"""
        w = str(word or "").strip()
        with self._lock:
            if w not in self.entries:
                return False
            del self.entries[w]
            self._order = [x for x in self._order if x != w]
            self._build_index_locked()
            self._write_file()
        print(f"[whitelist] 删除: {w}")
        return True

    def clear(self) -> bool:
        with self._lock:
            if not self.entries:
                return False
            self.entries = {}
            self._order = []
            self._idx = {}
            self._write_file()
        print("[whitelist] 已清空")
        return True

    def set_tone(self, tone: bool):
        """切换声调匹配模式（需重建索引）。"""
        with self._lock:
            self.tone = bool(tone)
            self._build_index_locked()

    def set_cand_mode(self, mode: str):
        """同长同音候选的取舍规则：recency（默认）/ lexicographic。"""
        m = "lexicographic" if str(mode) == "lexicographic" else "recency"
        with self._lock:
            self.cand_mode = m

    # ---- 查询 ----
    def words(self):
        return list(self._order)

    def __len__(self):
        return len(self.entries)

    def info(self):
        return dict(self.entries)

    def snapshot(self):
        """识别线程取用：当前索引快照（重建时整体替换，读端安全）。"""
        return self._idx

    def get(self, w):
        return self.entries.get(str(w or "").strip())


_manager = None
_manager_lock = threading.Lock()


def get_manager() -> Whitelist:
    global _manager
    if _manager is None:
        with _manager_lock:
            if _manager is None:
                _manager = Whitelist()
    return _manager


# 模块级单例别名（纠错函数用它；导入时即就绪）
WHITELIST = get_manager()


def parse_words(text: str):
    """把用户粘贴/导入的词表文本拆成词列表（清洗时间戳、来源括注等尾巴）。

    一行一个或多个词，分隔符=空格/逗号/顿号/分号。
    兼容从白名单文件里复制出的「项目 2026-11-24 14:05」「同音字 (手动添加)」。
    日期/时间这类纯数字尾巴会被丢弃（add() 也会因含标点而拒绝）。
    """
    out = []
    for line in (text or "").splitlines():
        s = _SRC_RE.sub("", line.strip())
        s = _TS_RE.sub("", s).strip()
        if not s:
            continue
        for t in re.split(r"[\s,，、;；/／]+", s):
            if not t:
                continue
            if re.search(r"\d", t):
                t = _TS_RE.sub("", t).strip()
                if re.search(r"\d", t) and not re.search(r"[\u4e00-\u9fff A-Za-z]", t):
                    continue        # 纯数字尾巴（时间戳碎片）→ 丢弃
            if t:
                out.append(t)
    return out


# ---- 同音纠错 ----
def _seg_tokens(seg: str):
    """把一段中日韩文字按字拆成 token：(原字, 拼音读音元组)。"""
    tone = WHITELIST.tone
    return [(ch, char_readings(ch, tone)) for ch in seg]


def _all_keys(parts):
    """把若干 token（各含若干拼音）展开成完整拼音序列集合。

    与 phonetics() 同一拼法：左到右「已累积 + _SEP + 当前字读音」。
    """
    keys = [""]
    for opt in parts:
        keys = [f"{k}{_SEP}{p}" if k else p for k in keys for p in opt]
        if len(keys) > _MAX_PHONEMICS * 2:
            return ()
    return tuple(keys)


def _cands_at(toks, pos, idx):
    """pos 处可替换的白名单词候选：[(长度, 加入序号, 词), ...] 已按优先级排序。"""
    n = len(toks)
    out = []
    for ln in range(min(8, n - pos), 0, -1):
        for key in _all_keys([t[1] for t in toks[pos:pos + ln]]):
            for _ln, i, w in idx.get(key, ()):
                if _ln == ln:
                    out.append((ln, i, w))
    # 去重（同一词可能由多个读音序列命中）
    seen = set()
    uniq = []
    for ln, i, w in out:
        if w in seen:
            continue
        seen.add(w)
        uniq.append((ln, i, w))
    uniq.sort(key=lambda t: (-t[0], -t[1]))
    return uniq


def _correct_seg(seg: str, log=None) -> str:
    """对一段连续中日韩文字做同音优先替换（区间调度，最长优先）。

    取舍规则：
      1. 最长优先（词越长越优先，避免"重新"被拆成"重"+"新"）；
      2. 同长同起点只能取一个，按 _CAND_MODE 决定：
         - recency（默认）：后加入白名单的优先（用户最近教过的更可能是本意）；
         - lexicographic：按字符排序靠后的优先。
    """
    if not HAS_PINYIN or len(WHITELIST) == 0 or not seg:
        return seg
    if len(seg) > _MAX_SEG_CHARS:
        return seg
    idx = WHITELIST.snapshot()
    if not idx:
        return seg
    recency = WHITELIST.cand_mode != "lexicographic"
    toks = _seg_tokens(seg)
    n = len(toks)
    cands = {}
    for p in range(n):
        c = _cands_at(toks, p, idx)
        if c:
            cands[p] = c
    memo = {}

    def better(a, b):
        """a 是否优于 b：(键, 替换串)。"""
        ka, sa = a if isinstance(a, tuple) else (0, a)
        kb, sb = b if isinstance(b, tuple) else (0, b)
        if recency:
            return (ka, sa) > (kb, sb)          # 后加入优先 → 同串取后加入者
        return sa > sb                            # 纯字符串比较

    def best_at(p):
        """从 p 起（可跳过若干字）得到的最优 (键, 替换串)。"""
        if p in memo:
            return memo[p]
        if p >= n:
            memo[p] = (0, "")
            return memo[p]
        cur = (0, toks[p][0] + best_at(p + 1)[1])
        for ln, ins, w in cands.get(p, ()):
            key = ins if recency else 0
            val = (key, w + best_at(p + ln)[1])
            if better(val, cur):
                cur = val
        memo[p] = cur
        return cur

    res = best_at(0)[1]
    if log is not None:
        _collect_hits(toks, cands, log)
    return res


def _collect_hits(toks, cands, log):
    """把替换实际采用的命中收集进 log：[(白名单词, 原文片段), ...]。"""
    n = len(toks)
    p = 0
    while p < n:
        for ln, _i, w in cands.get(p, ()):
            raw = "".join(toks[p + j][0] for j in range(ln))
            if w != raw:
                log.append((w, raw))
            p += ln
            break
        else:
            p += 1


def correct_text(text: str, log=None) -> str:
    """按白名单同音优先改写 ASR 文本；白名单为空或依赖缺失时原样返回。

    log: 传入 list 时收集命中 [(白名单词, 原文片段), ...]，便于日志核对。
    """
    if not text or not HAS_PINYIN or len(WHITELIST) == 0:
        return text
    if log is not None:
        if hasattr(log, "clear"):
            log.clear()
        else:
            del log[:]
    out = []
    pos = 0
    for s, e in is_cjk_run(text):
        if s > pos:
            out.append(text[pos:s])
        out.append(_correct_seg(text[s:e], log))
        pos = e
    if pos < len(text):
        out.append(text[pos:])
    res = "".join(out)
    return res if res else text
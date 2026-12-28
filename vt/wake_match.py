# -*- coding: utf-8 -*-
"""ASR 唤醒词匹配：把 ASR 识别文本与用户设定的唤醒词做**音节级拼音模糊匹配**。

背景（2026-11-15）：sherpa-onnx KWS zipformer 模型只对出厂训练过的词（"我说"）
真实人声可靠；自定义词（喵喵/你好等）即使音素序列正确、TTS 合成音能触发，
真实人声识别不可靠（vt 之前同样）。因此唤醒检测改走**流式 ASR 识别 + 拼音匹配**：
ASR 是通用中文识别，任何中文词都能识别，再用拼音模糊匹配容错 ASR 的同音错字
（如 "我说" 被识别成 "或说"：音节 [wo,shuo] vs [huo,shuo] 距离 1，仍命中）。

匹配策略（音节级编辑距离）：
  - 识别文本与唤醒词都转成拼音音节列表（pypinyin.lazy_pinyin，无声调）
  - 音节编辑距离 ≤ max_syl_diff 且音节数差 ≤ 1 → 命中
  - 音节级比字符级更稳：一个音节整体差异算 1 次，容忍同音/近音/加一音节
  - 阈值 1：容忍"或说/我说"、"我是说/我说"，但不触发"我说完了/我说"（距离 2）
"""
import pypinyin


def to_syllables(text: str):
    """文本 → 拼音音节列表（无声调）。如 '我说' → ['wo','shuo']。"""
    try:
        return [s for s in pypinyin.lazy_pinyin(text) if s]
    except Exception:
        return []


def _levenshtein(a: list, b: list):
    """两个列表的编辑距离（插入/删除/替换各计 1）。"""
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            cost = 0 if x == y else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return prev[-1]


def match_wake(text: str, wake_words, max_syl_diff: int = 1):
    """识别文本是否命中某唤醒词（音节级拼音模糊匹配）。

    返回命中的唤醒词；未命中返回 None。
    """
    if not text or not wake_words:
        return None
    ts = to_syllables(text)
    if not ts:
        return None
    best = None
    best_dist = max_syl_diff + 1
    for w in wake_words:
        w = (w or "").strip()
        if not w:
            continue
        ws = to_syllables(w)
        if not ws:
            continue
        # 识别音节数不能短于唤醒词（防 ASR 部分结果过早匹配，如"好"误配"你好"）
        # 且音节数差 ≤ 1（防"我说完了"这类长句误配"我说"）
        if len(ts) < len(ws) or len(ts) - len(ws) > 1:
            continue
        d = _levenshtein(ts, ws)
        if d <= max_syl_diff and d < best_dist:
            best = w
            best_dist = d
    return best

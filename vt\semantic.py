# -*- coding: utf-8 -*-
"""语义意图分类（本地轻量，参考 voice_todolist SemanticClassifier）。

模型：bge-small-zh-v1.5（中文句子 embedding，ONNX 22.9MB，onnxruntime）。
分类：文本 → 512 维 L2 归一化 embedding → 与预设意图代表句平均 embedding
      的余弦相似度取最高 → 命中意图；低于阈值视为普通口述文本（非命令）。

用途（vt 语音输入法）：识别语音命令的语义意图——发送 / 删除 / 换行 / 回车 /
空格 / 取消，用于控制文本注入。模型未就绪时返回普通文本（不影响采集流程）。

依赖：onnxruntime + numpy（均已随 sherpa_onnx 环境安装）。
"""
import json
import threading

import numpy as np
import onnxruntime as ort

from . import paths

# 意图类别 → 预设代表句（对称语义相似度，参考 voice_todolist 实测校准）
INTENTS = {
    "发送": ["发送", "发送消息", "点发送", "发送这条", "发出去", "提交", "发送给", "发送一下"],
    "删除": ["删除", "删除文字", "删掉", "清除", "清空", "退格", "撤销", "删除一个字", "删掉这个"],
    "换行": ["换行", "换一行", "新起一行", "下一行", "另起一行", "断行", "回车换行"],
    "回车": ["回车", "回车键", "确认", "确定", "按下回车", "回车确认"],
    "空格": ["空格", "空格键", "加空格", "空一格", "敲空格"],
    "取消": ["取消", "算了", "不要了", "撤销输入", "停止", "不说了", "取消发送"],
}

MAX_LEN = 128
THRESHOLD = 0.80          # 余弦相似度阈值（校准：清晰命令≈0.86+，普通口述≈0.56~0.76，取 0.80 分离）
CLS, SEP, UNK, PAD = 101, 102, 100, 0

# 中文单字按字符切分（BertTokenizer handle_chinese_chars）
_IS_CJK = [
    (0x4E00, 0x9FFF), (0x3400, 0x4DBF), (0xF900, 0xFAFF),
    (0x3000, 0x303F), (0xFF00, 0xFFEF),
]


class BertTokenizer:
    """BERT WordPiece 分词器（与 voice_todolist BertTokenizer 语义一致）。"""

    def __init__(self, tokenizer_json: str):
        with open(tokenizer_json, encoding="utf-8") as f:
            root = json.load(f)
        vocab = root["model"]["vocab"]
        self.token_to_id = vocab  # dict token->id

    @staticmethod
    def _is_cjk(ch: str) -> bool:
        c = ord(ch)
        for lo, hi in _IS_CJK:
            if lo <= c <= hi:
                return True
        return False

    @staticmethod
    def _is_control(ch: str) -> bool:
        c = ord(ch)
        return (0x00 <= c <= 0x1F) or (0x7F <= c <= 0x9F) or c in (0x200B, 0x200C, 0x200D, 0xFEFF)

    def _normalize(self, raw: str) -> str:
        sb = []
        for ch in raw:
            if self._is_control(ch):
                continue
            if self._is_cjk(ch):
                sb.append(' ')
                sb.append(ch)
                sb.append(' ')
            else:
                sb.append(ch)
        return "".join(sb).strip()

    def _word_piece(self, word: str):
        out = []
        if not word:
            return out
        if word in self.token_to_id:
            return [word]
        start = 0
        while start < len(word):
            end = len(word)
            cur = None
            while start < end:
                sub = word[start:end]
                if start > 0:
                    sub = "##" + sub
                if sub in self.token_to_id:
                    cur = sub
                    break
                end -= 1
            if cur is None:
                out.append("[UNK]")
                return out
            out.append(cur)
            start = end
        return out

    def encode(self, text: str, max_len: int = MAX_LEN):
        """返回 (input_ids, attention_mask)，长度 max_len。"""
        norm = self._normalize(text or "")
        ids = [CLS]
        for word in norm.split():
            for sub in self._word_piece(word):
                ids.append(self.token_to_id.get(sub, UNK))
                if len(ids) >= max_len - 1:
                    break
            if len(ids) >= max_len - 1:
                break
        ids.append(SEP)
        if len(ids) > max_len:
            ids = ids[:max_len]
        input_ids = np.zeros(max_len, dtype=np.int64)
        mask = np.zeros(max_len, dtype=np.int64)
        for i, v in enumerate(ids):
            input_ids[i] = v
            mask[i] = 1
        return input_ids, mask


class SemanticClassifier:
    """bge-small-zh 语义意图分类器（线程安全：分类加锁，复用输入缓冲）。"""

    def __init__(self):
        self._loaded = False
        self._lock = threading.Lock()
        self._session = None
        self._tokenizer = None
        self._intent_embs = {}   # intent -> normalized 512 维平均 embedding
        self._names = list(INTENTS.keys())

    @property
    def loaded(self):
        return self._loaded

    def load(self):
        """加载 bge 模型 + tokenizer + 预计算意图代表句 embedding。幂等。"""
        with self._lock:
            if self._loaded:
                return True
            model_dir = paths.MODELS_DIR / "bge-small-zh"
            model_file = model_dir / "model.onnx"
            tok_file = model_dir / "tokenizer.json"
            if not model_file.exists() or not tok_file.exists():
                print("[semantic] bge 模型未找到，语义分类不可用")
                return False
            self._tokenizer = BertTokenizer(str(tok_file))
            self._session = ort.InferenceSession(
                str(model_file), providers=["CPUExecutionProvider"])
            for intent, reps in INTENTS.items():
                embs = [self._embed(r) for r in reps]
                avg = np.mean(np.stack(embs), axis=0)
                self._intent_embs[intent] = self._l2(avg)
            self._loaded = True
            print(f"[semantic] bge 语义分类就绪（{len(self._names)} 意图）")
            return True

    def _embed(self, text: str) -> np.ndarray:
        input_ids, mask = self._tokenizer.encode(text)
        token_type = np.zeros_like(input_ids)
        res = self._session.run(None, {
            "input_ids": input_ids[None, :],
            "attention_mask": mask[None, :],
            "token_type_ids": token_type[None, :],
        })
        hidden = res[0]                       # [1, max_len, 512]
        real = mask > 0
        vec = hidden[0][real].mean(axis=0)    # mean pooling over real tokens
        return self._l2(vec)

    @staticmethod
    def _l2(v: np.ndarray) -> np.ndarray:
        n = np.linalg.norm(v)
        return v / n if n > 1e-9 else v

    def classify(self, text: str):
        """返回 (intent, score)。命中意图返回意图名；否则 ("", score)。"""
        if not self._loaded or not text:
            return "", 0.0
        with self._lock:
            try:
                v = self._embed(text)
                best, best_s = "", 0.0
                for intent, emb in self._intent_embs.items():
                    s = float(np.dot(v, emb))
                    if s > best_s:
                        best_s, best = s, intent
                if best_s >= THRESHOLD:
                    return best, best_s
                return "", best_s
            except Exception as e:
                print(f"[semantic] 分类异常: {e}")
                return "", 0.0


# 模块级单例（懒加载）
_classifier = None


def get_classifier() -> SemanticClassifier:
    global _classifier
    if _classifier is None:
        _classifier = SemanticClassifier()
    return _classifier

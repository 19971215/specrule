"""中文分词与 BM25 打分（纯标准库）。

设计说明：
本工程面向中文技术规范文本，采用「汉字二元组（bigram）+ 英文数字词」的分词策略。
中文不依赖 jieba 也能得到可用的检索效果，且完全可复现、无三方依赖。
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Dict, Iterable, List, Sequence

_CJK = r"\u4e00-\u9fff"
_ASCII_RE = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")
_CJK_RUN_RE = re.compile(rf"[{_CJK}]+")

# 极少量停用字，避免"的""是"等构成的高频二元组污染检索
_STOP_CHARS = set("的了是在和与及或对为把被则应可要")

K1 = 1.5
B = 0.75


def tokenize(text: str) -> List[str]:
    """把文本切成检索词。中文取二元组，英文/数字取整词。"""
    if not text:
        return []
    low = text.lower()
    tokens: List[str] = []

    for m in _ASCII_RE.finditer(low):
        tokens.append(m.group())

    for run in _CJK_RUN_RE.findall(low):
        # 单字串退化为单字
        if len(run) == 1:
            if run not in _STOP_CHARS:
                tokens.append(run)
            continue
        for i in range(len(run) - 1):
            bigram = run[i : i + 2]
            if bigram[0] in _STOP_CHARS and bigram[1] in _STOP_CHARS:
                continue
            tokens.append(bigram)
    return tokens


class BM25:
    """经典 BM25 实现，附词项覆盖率计算，用于拒答判定。"""

    def __init__(self, docs: Sequence[str]):
        self.doc_tokens: List[Counter] = [Counter(tokenize(d)) for d in docs]
        self.doc_len: List[int] = [sum(c.values()) for c in self.doc_tokens]
        self.n_docs = len(docs)
        self.avg_len = (sum(self.doc_len) / self.n_docs) if self.n_docs else 0.0

        df: Counter = Counter()
        for c in self.doc_tokens:
            for term in c:
                df[term] += 1
        self.idf: Dict[str, float] = {}
        for term, freq in df.items():
            # 带 1 平滑的 IDF，避免负值
            self.idf[term] = math.log(1.0 + (self.n_docs - freq + 0.5) / (freq + 0.5))

    def score(self, query_tokens: Iterable[str], doc_idx: int) -> float:
        q = list(query_tokens)
        if not q:
            return 0.0
        tf = self.doc_tokens[doc_idx]
        dl = self.doc_len[doc_idx] or 1
        total = 0.0
        for term in q:
            f = tf.get(term)
            if not f:
                continue
            idf = self.idf.get(term, 0.0)
            total += idf * (f * (K1 + 1)) / (f + K1 * (1 - B + B * dl / (self.avg_len or 1)))
        return total

    def coverage(self, query_tokens: Iterable[str], doc_idx: int) -> float:
        """查询词项被文档覆盖的比例，用于"规范里根本没有这条"的判定。"""
        q = set(query_tokens)
        if not q:
            return 0.0
        tf = self.doc_tokens[doc_idx]
        hit = sum(1 for t in q if t in tf)
        return hit / len(q)

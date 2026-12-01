"""条文检索：BM25 为主，可选向量召回，RRF 融合。

默认模式（无任何配置）即为 BM25，开箱可跑；
配置了向量服务（Ollama / 任意 OpenAI 兼容 /embeddings 接口）后自动升级为混合检索。
"""

from __future__ import annotations

import json
import math
import os
import urllib.request
from typing import Any, Dict, List, Optional, Sequence

from .models import Clause
from .synonyms import expand
from .text import BM25, tokenize

RRF_K = 60


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class SpecIndex:
    def __init__(self, clauses: List[Clause], dense_vectors: Optional[List[List[float]]] = None):
        self.clauses = clauses
        self.bm25 = BM25([c.index_text for c in clauses])
        self.dense_vectors = dense_vectors
        self.dense_active = dense_vectors is not None

    # ---------- 混合检索 ----------
    def search(self, query: str, k: int = 5) -> List[Dict[str, Any]]:
        # 打分用扩写后的查询（口语 -> 规范用词）；覆盖率用原始查询，避免扩写稀释拒答阈值
        q_tokens = tokenize(expand(query))
        raw_tokens = tokenize(query)
        bm25_scores = [self.bm25.score(q_tokens, i) for i in range(len(self.clauses))]
        bm25_rank = sorted(range(len(bm25_scores)), key=lambda i: bm25_scores[i], reverse=True)

        dense_rank: List[int] = []
        dense_scores: List[float] = []
        if self.dense_active:
            qvec = embed_texts([query])[0]
            dense_scores = [_cosine(qvec, v) for v in self.dense_vectors]  # type: ignore[arg-type]
            dense_rank = sorted(range(len(dense_scores)), key=lambda i: dense_scores[i], reverse=True)

        # RRF 融合（仅取各自前 20，降低长尾噪声）
        rrf: Dict[int, float] = {}
        for rank, idx in enumerate(bm25_rank[:20]):
            rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (RRF_K + rank + 1)
        for rank, idx in enumerate(dense_rank[:20]):
            rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (RRF_K + rank + 1)

        fused_rank = sorted(rrf, key=lambda i: rrf[i], reverse=True)
        results: List[Dict[str, Any]] = []
        for idx in fused_rank[:k]:
            results.append(
                {
                    "clause": self.clauses[idx],
                    "score": rrf.get(idx, 0.0),
                    "bm25": bm25_scores[idx],
                    "coverage": self.bm25.coverage(raw_tokens, idx),
                    "dense": dense_scores[idx] if self.dense_active and dense_scores else None,
                }
            )
        return results


# ---------------- 可选向量后端 ----------------
def embed_texts(texts: List[str]) -> List[List[float]]:
    """调用 OpenAI 兼容 /embeddings 接口。未配置时返回零向量（不启用）。"""
    base = os.getenv("EMBED_BASE_URL", "").rstrip("/")
    key = os.getenv("EMBED_API_KEY", "")
    model = os.getenv("EMBED_MODEL", "bge-m3")
    if not base:
        raise RuntimeError("未配置 EMBED_BASE_URL，无法启用向量检索")

    payload = json.dumps({"model": model, "input": texts}).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/embeddings",
        data=payload,
        headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [item["embedding"] for item in data["data"]]


def build_index(clauses: List[Clause], use_dense: bool | None = None) -> SpecIndex:
    if use_dense is None:
        use_dense = bool(os.getenv("EMBED_BASE_URL"))
    if not use_dense:
        return SpecIndex(clauses)
    try:
        vectors = embed_texts([c.index_text for c in clauses])
        return SpecIndex(clauses, vectors)
    except Exception as exc:  # 向量服务不可用则优雅退化为 BM25
        print(f"[warn] 向量检索不可用，已退化为 BM25：{exc}")
        return SpecIndex(clauses)

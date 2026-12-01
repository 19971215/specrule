"""溯源问答：检索 -> 双阈值拒答 -> 引用式作答。

两种作答模式：
- extractive（默认，零成本）：直接给出命中条文原文 + 条号，不作任何"生成"，不可能编造；
- llm（可选，需配置 API）：让模型基于给定条文组织语言，但强制要求逐句标注条号。
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from typing import Any, Dict, List, Optional

from .index import SpecIndex

MIN_SCORE = 1.5      # BM25 绝对相关度下限
MIN_COVERAGE = 0.45  # 查询词项覆盖率下限

REFUSE_MSG = (
    "**未找到对应条款。**\n\n"
    "当前条文库中没有与该问题匹配的规范条文，因此不作回答。"
    "请补充关键词（如结构部位、材料、环境类别），或核对问题是否属于本库覆盖的规范范围。"
)

_SENT_SPLIT = re.compile(r"[。；\n]")
_DIGIT = re.compile(r"\d")


def key_sentence(text: str) -> str:
    """挑出含数值的那句话作为"关键结论句"。"""
    sents = [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]
    with_num = [s for s in sents if _DIGIT.search(s)]
    if with_num:
        return max(with_num, key=len)
    return sents[0] if sents else text


def _extractive_answer(top: List[Dict[str, Any]]) -> str:
    first = top[0]["clause"]
    parts = [f"**依据《{first.spec}》第 {first.clause_id} 条{'（' + first.title + '）' if first.title else ''}：**", ""]
    parts.append(f"> {first.text}")
    parts.append("")
    parts.append(f"**关键结论：** {key_sentence(first.text)}")
    if len(top) > 1:
        related = "；".join(f"《{r['clause'].spec}》第 {r['clause'].clause_id} 条" for r in top[1:4])
        parts.append("")
        parts.append(f"**相关条文：** {related}")
    parts.append("")
    parts.append("_以上为条文原文摘录，未作改写；工程使用请以现行规范正式版本核对。_")
    return "\n".join(parts)


def _llm_answer(question: str, top: List[Dict[str, Any]]) -> Optional[str]:
    base = os.getenv("LLM_BASE_URL", "").rstrip("/")
    key = os.getenv("LLM_API_KEY", "")
    model = os.getenv("LLM_MODEL", "")
    if not (base and key and model):
        return None

    ctx = "\n".join(
        f"[{i + 1}] 《{r['clause'].spec}》第{r['clause'].clause_id}条：{r['clause'].text}" for i, r in enumerate(top[:4])
    )
    system = (
        "你是路桥设计规范查询助手。只能依据给定的条文回答，禁止补充条文以外的任何数值或结论。"
        "每条结论后用 [n] 标注所依据的条文编号。若给定条文不足以回答，只输出：未找到对应条款。"
    )
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": f"条文：\n{ctx}\n\n问题：{question}"},
        ],
    }
    req = urllib.request.Request(
        f"{base}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


def answer(question: str, index: SpecIndex, use_llm: bool | None = None) -> Dict[str, Any]:
    t0 = time.perf_counter()
    results = index.search(question, k=5)

    refused = False
    reason = ""
    if not results:
        refused, reason = True, "条文库为空"
    else:
        top_score = results[0]["bm25"]
        top_cov = max(r["coverage"] for r in results[:2])
        if top_score < MIN_SCORE:
            refused, reason = True, f"相关度不足（BM25={top_score:.2f} < {MIN_SCORE}）"
        elif top_cov < MIN_COVERAGE:
            refused, reason = True, f"词项覆盖率不足（{top_cov:.2f} < {MIN_COVERAGE}）"

    if refused:
        return {
            "question": question,
            "refused": True,
            "reason": reason,
            "answer": REFUSE_MSG,
            "citations": [],
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "mode": "refuse",
        }

    top = results[:4]
    text = None
    if use_llm is None:
        use_llm = bool(os.getenv("LLM_API_KEY"))
    if use_llm:
        text = _llm_answer(question, top)
    mode = "llm" if text else "extractive"
    if not text:
        text = _extractive_answer(top)

    return {
        "question": question,
        "refused": False,
        "reason": "",
        "answer": text,
        "citations": [
            {
                "clause_id": r["clause"].clause_id,
                "spec": r["clause"].spec,
                "title": r["clause"].title,
                "text": r["clause"].text,
                "score": round(r["bm25"], 3),
                "coverage": round(r["coverage"], 3),
            }
            for r in top
        ],
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "mode": mode,
    }

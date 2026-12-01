"""数据模型与数据装载。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@dataclass
class Clause:
    """一条规范条文。

    这是整个项目的原子单位：检索按条、判定按条、引用按条。
    """

    clause_id: str
    spec: str
    text: str
    title: str = ""
    chapter: str = ""
    keywords: List[str] = field(default_factory=list)

    @property
    def ref(self) -> str:
        return f"{self.spec} 第{self.clause_id}条"

    @property
    def index_text(self) -> str:
        """参与检索的文本：标题 + 正文 + 关键词。"""
        parts = [self.title, self.text, " ".join(self.keywords)] if self.title else [self.text, " ".join(self.keywords)]
        return " ".join(p for p in parts if p)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Clause":
        return cls(
            clause_id=str(d["clause_id"]),
            spec=str(d["spec"]),
            text=str(d["text"]),
            title=str(d.get("title", "")),
            chapter=str(d.get("chapter", "")),
            keywords=list(d.get("keywords", [])),
        )


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_clauses(path: str | Path | None = None) -> List[Clause]:
    path = Path(path) if path else DATA_DIR / "clauses_demo.json"
    raw = _read_json(path)
    if isinstance(raw, dict):
        raw = raw.get("clauses", [])
    return [Clause.from_dict(item) for item in raw]


def load_rules(path: str | Path | None = None) -> List[Dict[str, Any]]:
    path = Path(path) if path else DATA_DIR / "rules_demo.json"
    raw = _read_json(path)
    if isinstance(raw, dict):
        raw = raw.get("rules", [])
    return list(raw)


def load_golden(path: str | Path | None = None) -> List[Dict[str, Any]]:
    path = Path(path) if path else DATA_DIR / "golden_queries.json"
    raw = _read_json(path)
    if isinstance(raw, dict):
        raw = raw.get("queries", [])
    return list(raw)

"""把规范 PDF / TXT 拆成"条文级"结构化数据。

关键设计：按"条号"切分，而不是按字数切分。条文本身就是最小语义单元，
按条切分能保留完整的"适用条件 + 限值 + 量纲"，检索与引用都不串味。

用法：
    python -m specrule.parse_spec --pdf 规范.pdf --spec "JTG D60-2015" --out data/clauses.json
    python -m specrule.parse_spec --txt 规范.txt --spec "JTG D62-2018" --out data/clauses.json

依赖：PDF 解析需要 PyMuPDF（pip install pymupdf）；TXT 无需任何依赖。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List

# 条号：3.1.2 / 4.1 / 6.2.1-1 之类
CLAUSE_START = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){1,3})\s*(.*)$")
CHAPTER = re.compile(r"^\s*第\s*([一二三四五六七八九十\d]+)\s*章\s*(.*)$")
PAGE_NOISE = re.compile(r"^\s*[-—]?\s*\d{1,3}\s*[-—]?\s*$")


def extract_text(pdf_path: Path) -> str:
    try:
        import fitz  # PyMuPDF
    except ImportError:
        raise SystemExit("缺少 PyMuPDF，请先执行：pip install pymupdf")
    doc = fitz.open(str(pdf_path))
    return "\n".join(page.get_text("text") for page in doc)


def split_clauses(text: str, spec: str) -> List[Dict[str, object]]:
    clauses: List[Dict[str, object]] = []
    chapter = ""
    current: Dict[str, object] | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or PAGE_NOISE.match(line):
            continue

        if CHAPTER.match(line):
            chapter = line
            continue

        m = CLAUSE_START.match(line)
        # 排除类似 "2021.10" 这种非条号行，要求条号后面必须跟中文
        if m and re.search(r"[\u4e00-\u9fff]", m.group(2)):
            if current:
                clauses.append(current)
            current = {
                "clause_id": m.group(1),
                "spec": spec,
                "chapter": chapter,
                "title": "",
                "text": m.group(2).strip(),
                "keywords": [],
            }
            continue

        if current is not None:
            current["text"] = str(current["text"]) + " " + line

    if current:
        clauses.append(current)

    for c in clauses:
        body = str(c["text"])
        # 标题：正文开头若为不含数字的短句且以冒号/空格结尾，可提取
        first = re.split(r"[。；]", body, maxsplit=1)[0]
        if len(first) <= 30 and not re.search(r"\d", first) and first != body:
            c["title"] = first.strip()
    return clauses


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="规范 PDF → 条文级 JSON")
    p.add_argument("--pdf")
    p.add_argument("--txt")
    p.add_argument("--spec", required=True, help="规范名称与版本，如 JTG D60-2015")
    p.add_argument("--out", default="data/clauses.json")
    args = p.parse_args(argv)

    if args.pdf:
        text = extract_text(Path(args.pdf))
    elif args.txt:
        text = Path(args.txt).read_text(encoding="utf-8", errors="ignore")
    else:
        raise SystemExit("请提供 --pdf 或 --txt")

    clauses = split_clauses(text, args.spec)
    if not clauses:
        raise SystemExit("未识别到条文，请检查 PDF 文本层是否为扫描件（扫描件需先 OCR）")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"clauses": clauses}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已解析 {len(clauses)} 条，写入 {out}")
    for c in clauses[:5]:
        print(f"  {c['clause_id']}: {str(c['text'])[:40]}...")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""命令行入口。

用法：
    python -m specrule.cli ask "特大桥的设计使用年限是多少"
    python -m specrule.cli check --span 40 --road_class 高速 --load_class 公路-II级 --struct_type 预应力混凝土 --concrete_grade C35 --env_class II类 --cover 40
    python -m specrule.cli info
"""

from __future__ import annotations

import argparse
import json
import sys

from . import audit
from .index import build_index
from .models import load_clauses, load_rules
from .qa import answer
from .rule_engine import evaluate

PARAM_FIELDS = {
    "span": "跨径(m)",
    "pier_height": "墩高(m)",
    "road_class": "公路等级",
    "load_class": "汽车荷载等级",
    "struct_type": "结构类型",
    "concrete_grade": "混凝土强度等级",
    "env_class": "环境类别",
    "cover": "保护层厚度(mm)",
    "intensity": "抗震设防烈度",
}


def _build_state():
    clauses = load_clauses()
    rules = load_rules()
    clause_map = {(c.spec, c.clause_id): c for c in clauses}
    index = build_index(clauses)
    return clauses, rules, clause_map, index


def cmd_ask(args) -> int:
    clauses, _, _, index = _build_state()
    result = answer(args.question, index)
    audit.log(args.actor, "ask", {"question": args.question}, result, result["latency_ms"])
    print(result["answer"])
    if result["citations"]:
        print("\n--- 引用 ---")
        for c in result["citations"]:
            print(f"[{c['spec']} {c['clause_id']}] score={c['score']} coverage={c['coverage']}")
    print(f"\n(耗时 {result['latency_ms']} ms, 模式 {result['mode']})")
    return 0


def cmd_check(args) -> int:
    _, rules, clause_map, _ = _build_state()
    params = {k: v for k, v in vars(args).items() if k in PARAM_FIELDS and v not in (None, "")}
    result = evaluate(params, rules, clause_map)
    audit.log(args.actor, "check", params, {"verdict": result["verdict"]})
    print(f"结论：{result['verdict']}  （合规 {result['counts']['pass']} / 不合规 {result['counts']['fail']} / 待复核 {result['counts']['review']}）")
    for item in result["items"]:
        mark = {"pass": "PASS", "fail": "FAIL", "review": "REVIEW"}[item["status"]]
        print(f"  [{mark}] {item['name']}：{item['actual']} vs {item['expected']}  -> {item['spec']} {item['clause']}条")
        if item["note"]:
            print(f"         {item['note']}")
    return 0


def cmd_info(_args) -> int:
    clauses, rules, _, index = _build_state()
    print(f"条文库：{len(clauses)} 条，覆盖规范 {len({c.spec for c in clauses})} 部")
    print(f"规则库：{len(rules)} 条")
    print(f"检索模式：{'BM25 + 向量（RRF 融合）' if index.dense_active else 'BM25（纯本地）'}")
    for spec in sorted({c.spec for c in clauses}):
        n = sum(1 for c in clauses if c.spec == spec)
        print(f"  - {spec}: {n} 条")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="specrule", description="规尺 · 路桥设计规范智能审查引擎")
    p.add_argument("--actor", default="cli", help="操作人标识（用于审计）")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("ask", help="规范条文溯源问答")
    a.add_argument("question")
    a.set_defaults(func=cmd_ask)

    c = sub.add_parser("check", help="设计参数合规判定")
    c.add_argument("--span", help="单孔跨径，如 40 或 4000cm")
    c.add_argument("--pier-height", dest="pier_height", help="墩高(m)")
    c.add_argument("--road-class", dest="road_class", help="公路等级：高速/一级/二级/三级")
    c.add_argument("--load-class", dest="load_class", help="汽车荷载等级：公路-I级/公路-II级")
    c.add_argument("--struct-type", dest="struct_type", help="结构类型：钢筋混凝土/预应力混凝土")
    c.add_argument("--concrete-grade", dest="concrete_grade", help="混凝土强度等级，如 C40")
    c.add_argument("--env-class", dest="env_class", help="环境类别：I类/II类/III类/IV类")
    c.add_argument("--cover", help="最外层钢筋保护层厚度(mm)")
    c.add_argument("--intensity", help="抗震设防烈度：6/7/8/9")
    c.set_defaults(func=cmd_check)

    i = sub.add_parser("info", help="查看条文库与规则库概况")
    i.set_defaults(func=cmd_info)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

"""离线评测：一条命令复现全部指标。

    python eval.py

输出：控制台汇总 + eval/REPORT.md（可直接贴进 README）
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from specrule.index import build_index  # noqa: E402
from specrule.models import load_clauses, load_rules  # noqa: E402
from specrule.qa import MIN_COVERAGE, MIN_SCORE, answer  # noqa: E402
from specrule.rule_engine import evaluate  # noqa: E402

K = 3


def fmt_key(clause) -> str:
    return f"{clause.spec}|{clause.clause_id}"


def load_queries(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f).get("queries", [])


def main() -> int:
    clauses = load_clauses()
    rules = load_rules()
    clause_map = {(c.spec, c.clause_id): c for c in clauses}

    golden = load_queries(ROOT / "data" / "golden_queries.json")
    hard = load_queries(ROOT / "data" / "golden_queries_hard.json")
    holdout = load_queries(ROOT / "data" / "golden_queries_holdout.json")
    stress = load_queries(ROOT / "data" / "golden_queries_stress.json")

    t0 = time.perf_counter()
    index = build_index(clauses, use_dense=False)
    build_ms = (time.perf_counter() - t0) * 1000

    latencies = []
    failures = []

    def run_locate(items, label):
        total = hit = 0
        for item in items:
            total += 1
            t = time.perf_counter()
            results = index.search(item["question"], k=K)
            latencies.append((time.perf_counter() - t) * 1000)
            got = [fmt_key(r["clause"]) for r in results]
            if any(e in got for e in item["expected"]):
                hit += 1
            else:
                failures.append((label, item["id"], item["question"], f"期望 {item['expected']}，实际 Top3={got}"))
        return total, hit

    main_total, main_hit = run_locate([g for g in golden if g["type"] == "locate"], "主集")
    hard_total, hard_hit = run_locate(hard, "难例")
    hold_total, hold_hit = run_locate(holdout, "留出")

    def run_refuse(items, label):
        total = ok = 0
        for item in items:
            total += 1
            t = time.perf_counter()
            result = answer(item["question"], index, use_llm=False)
            latencies.append((time.perf_counter() - t) * 1000)
            if result["refused"]:
                ok += 1
            else:
                failures.append((label, item["id"], item["question"],
                                 f"未拒答，命中 {result['citations'][0]['spec']} {result['citations'][0]['clause_id']}"))
        return total, ok

    refuse_total, refuse_ok = run_refuse([g for g in golden if g["type"] == "refuse"], "拒答")
    stress_total, stress_ok = run_refuse(stress, "对抗")

    judge_total = judge_ok = 0
    for item in [g for g in golden if g["type"] == "judge"]:
        judge_total += 1
        t = time.perf_counter()
        result = evaluate(item["params"], rules, clause_map)
        latencies.append((time.perf_counter() - t) * 1000)
        if result["code"] == item["expected"]:
            judge_ok += 1
        else:
            failures.append(("判定", item["id"], json.dumps(item["params"], ensure_ascii=False),
                             f"期望 {item['expected']}，实际 {result['code']}"))

    def rate(a, b):
        return a / b * 100 if b else 0.0

    main_rate = rate(main_hit, main_total)
    hard_rate = rate(hard_hit, hard_total)
    hold_rate = rate(hold_hit, hold_total)
    judge_rate = rate(judge_ok, judge_total)
    refuse_rate = rate(refuse_ok, refuse_total)
    stress_rate = rate(stress_ok, stress_total)

    core_total = main_total + judge_total + refuse_total
    core_pass = main_hit + judge_ok + refuse_ok
    all_total = core_total + hard_total + hold_total + stress_total
    all_pass = core_pass + hard_hit + hold_hit + stress_ok
    avg_lat = sum(latencies) / len(latencies) if latencies else 0

    report = f"""# SpecRule 评测报告

> 由 `python eval.py` 自动生成，离线可复现，不消耗任何大模型 Token。
> 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}

## 运行配置

| 项目 | 值 |
| :--- | :--- |
| 条文库规模 | {len(clauses)} 条 / {len({c.spec for c in clauses})} 部规范 |
| 规则库规模 | {len(rules)} 条 |
| 检索模式 | BM25 + 领域同义词扩展（纯本地，无向量服务） |
| 拒答阈值 | BM25 ≥ {MIN_SCORE} 且 原始查询覆盖率 ≥ {MIN_COVERAGE} |
| 定位命中判定 | Top-{K} |
| 索引构建耗时 | {build_ms:.1f} ms |

## 指标汇总

| 评测维度 | 样本数 | 通过 | 通过率 |
| :--- | :---: | :---: | :---: |
| 条文定位 @{K}（主集） | {main_total} | {main_hit} | **{main_rate:.1f}%** |
| 条文定位 @{K}（口语化难例，参与过同义词调优） | {hard_total} | {hard_hit} | **{hard_rate:.1f}%** |
| 条文定位 @{K}（**留出集，写完即冻结**） | {hold_total} | {hold_hit} | **{hold_rate:.1f}%** |
| 合规判定准确率 | {judge_total} | {judge_ok} | **{judge_rate:.1f}%** |
| 拒答正确率（应拒尽拒） | {refuse_total} | {refuse_ok} | **{refuse_rate:.1f}%** |
| 越界拒答（对抗切片：领域相邻但本库不覆盖） | {stress_total} | {stress_ok} | **{stress_rate:.1f}%** |
| **核心集总体** | **{core_total}** | **{core_pass}** | **{rate(core_pass, core_total):.1f}%** |
| **全部切片总体** | **{all_total}** | **{all_pass}** | **{rate(all_pass, all_total):.1f}%** |

单次查询平均耗时：**{avg_lat:.2f} ms**（本地 CPU，无 GPU，无网络调用）

## 未通过样本

"""
    if failures:
        report += "| 切片 | ID | 输入 | 说明 |\n| :--- | :--- | :--- | :--- |\n"
        for label, fid, inp, why in failures:
            report += f"| {label} | {fid} | {str(inp)[:50]} | {why[:110]} |\n"
    else:
        report += "无。全部样本通过。\n"

    report += """
## 指标口径与边界（请如实阅读）

- **条文定位命中率**：标准条号出现在 Top-3 即算命中。工程场景下给 3 条候选供设计人核对是可接受的产品形态。
- **三组切片为什么要分开报**：
  - 主集问法与条文用词接近，高命中是必然；
  - 难例题暴露出词面不匹配（"钢筋外面那层"↔"保护层厚度"），同义词扩展是据此迭代出来的，因此这组数字**含调参影响**，不作为独立泛化证据；
  - 留出集是加同义词**之前**就写好的，写完即冻结、未再调整。它才是"这套方法能不能泛化"的证据。
  - 三组放在一起看，才知道真实水平在哪，而不是只挑最好看的那个数字。
- **合规判定准确率**：以整体结论（合规 / 不合规 / 需人工复核）与预期一致为准，不逐条比对规则命中。
- **拒答正确率**：问题超出条文库覆盖范围时必须拒答，衡量"不编造"的能力，比答对更重要。
- **不做的事**：不统计"答案像不像人写的""措辞是否优美"。本项目只关注可判定、可复现的部分。
"""
    (ROOT / "eval" / "REPORT.md").write_text(report, encoding="utf-8")

    print(f"条文定位 @{K} 主集：{main_hit}/{main_total} = {main_rate:.1f}%")
    print(f"条文定位 @{K} 难例：{hard_hit}/{hard_total} = {hard_rate:.1f}%")
    print(f"条文定位 @{K} 留出：{hold_hit}/{hold_total} = {hold_rate:.1f}%")
    print(f"合规判定：{judge_ok}/{judge_total} = {judge_rate:.1f}%")
    print(f"拒答正确：{refuse_ok}/{refuse_total} = {refuse_rate:.1f}%")
    print(f"越界拒答（对抗）：{stress_ok}/{stress_total} = {stress_rate:.1f}%")
    print(f"核心集：{core_pass}/{core_total} = {rate(core_pass, core_total):.1f}%   "
          f"全部切片：{all_pass}/{all_total} = {rate(all_pass, all_total):.1f}%")
    print(f"平均耗时 {avg_lat:.2f} ms")
    if failures:
        print("\n未通过样本：")
        for f in failures:
            print(f"  [{f[0]}][{f[1]}] {f[2]} -> {f[3]}")
    print("\n报告已写入 eval/REPORT.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

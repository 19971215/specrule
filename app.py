"""规尺 SpecRule · 交互工作台（Streamlit）

启动：
    pip install streamlit
    streamlit run app.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from specrule import audit  # noqa: E402
from specrule.index import build_index  # noqa: E402
from specrule.models import load_clauses, load_rules  # noqa: E402
from specrule.qa import answer  # noqa: E402
from specrule.rule_engine import evaluate  # noqa: E402

st.set_page_config(page_title="规尺 SpecRule · 路桥规范智能审查", page_icon="📐", layout="wide")


@st.cache_resource(show_spinner="正在建索引…")
def get_state():
    clauses = load_clauses()
    rules = load_rules()
    clause_map = {(c.spec, c.clause_id): c for c in clauses}
    index = build_index(clauses)
    return clauses, rules, clause_map, index


clauses, rules, clause_map, index = get_state()

st.title("📐 规尺 SpecRule")
st.caption("路桥设计规范智能审查引擎 · 条文级检索 + 参数合规判定 + 全链路审计")

st.warning(
    "**示例数据提示**：内置条文与规则为结构示例，数值仅用于演示引擎能力，"
    "**不得作为设计依据**。正式使用请用 `specrule/parse_spec.py` 从正版规范 PDF 重新生成条文库。",
    icon="⚠️",
)

col_a, col_b, col_c = st.columns(3)
col_a.metric("条文库", f"{len(clauses)} 条", f"{len({c.spec for c in clauses})} 部规范")
col_b.metric("规则库", f"{len(rules)} 条", "示例阈值")
col_c.metric("检索模式", "混合检索" if index.dense_active else "BM25 本地", "无网络调用")

tab_qa, tab_check, tab_eval, tab_audit = st.tabs(["条文溯源问答", "参数合规审查", "评测报告", "审计记录"])

# ---------------- 条文问答 ----------------
with tab_qa:
    st.markdown("##### 用自然语言查规范：回答只来自条文原文，并强制给出条号")
    question = st.text_input(
        "输入问题",
        placeholder="例如：特大桥的设计使用年限是多少年？",
        key="qa_input",
    )
    if st.button("查询", type="primary", key="qa_btn") and question.strip():
        result = answer(question.strip(), index)
        audit.log("web", "ask", {"question": question}, result, result["latency_ms"])

        if result["refused"]:
            st.error(result["answer"])
            st.caption(f"拒答原因：{result['reason']}")
        else:
            st.markdown(result["answer"])
            st.caption(f"耗时 {result['latency_ms']} ms · 模式 {result['mode']}")
            for i, c in enumerate(result["citations"], 1):
                with st.expander(f"[{i}] 《{c['spec']}》第 {c['clause_id']} 条 · 相关度 {c['score']}"):
                    st.write(c["text"])
                    st.caption(f"词项覆盖率 {c['coverage']} · 标题：{c['title'] or '—'}")

# ---------------- 参数审查 ----------------
with tab_check:
    st.markdown("##### 填一组设计参数，逐条对照规则给出合规结论")
    with st.form("check_form"):
        r1 = st.columns(3)
        span = r1[0].text_input("单孔跨径（m）", value="40", help="也可写 4000cm，系统会自动换算")
        pier_height = r1[1].text_input("墩高（m）", value="20")
        intensity = r1[2].selectbox("抗震设防烈度", ["6", "7", "8", "9"], index=1)

        r2 = st.columns(3)
        road_class = r2[0].selectbox("公路等级", ["高速", "一级", "二级", "三级"])
        load_class = r2[1].selectbox("汽车荷载等级", ["公路-I级", "公路-II级"])
        struct_type = r2[2].selectbox("结构类型", ["钢筋混凝土", "预应力混凝土"])

        r3 = st.columns(3)
        concrete_grade = r3[0].selectbox("混凝土强度等级", ["C25", "C30", "C35", "C40", "C45", "C50", "C60"], index=1)
        env_class = r3[1].selectbox("环境类别", ["I类", "II类", "III类", "IV类"])
        cover = r3[2].text_input("最外层钢筋保护层厚度（mm）", value="35", help="也可写 4.2cm")

        submitted = st.form_submit_button("开始审查", type="primary")

    if submitted:
        params = {
            "span": span, "pier_height": pier_height, "intensity": intensity,
            "road_class": road_class, "load_class": load_class, "struct_type": struct_type,
            "concrete_grade": concrete_grade, "env_class": env_class, "cover": cover,
        }
        result = evaluate(params, rules, clause_map)
        audit.log("web", "check", params, {"verdict": result["verdict"]})

        if result["code"] == "fail":
            st.error(f"结论：{result['verdict']}")
        elif result["code"] == "review":
            st.warning(f"结论：{result['verdict']}")
        else:
            st.success(f"结论：{result['verdict']}")

        st.caption(
            f"合规 {result['counts']['pass']} 项 · 不合规 {result['counts']['fail']} 项 · 待复核 {result['counts']['review']} 项"
        )

        for item in result["items"]:
            icon = {"pass": "✅", "fail": "❌", "review": "⚠️"}[item["status"]]
            with st.expander(f"{icon} {item['name']}（{item['spec']} {item['clause']}条）"):
                st.write(f"**实际值**：{item['actual']}　**规范要求**：{item['expected']}")
                if item["note"]:
                    st.info(item["note"])
                if item.get("clause_text"):
                    st.markdown(f"> {item['clause_text']}")

        if result["skipped"]:
            st.markdown("**未判定项（缺少前提参数）**")
            for s in result["skipped"]:
                st.caption(f"- {s['name']}：缺少 {', '.join(s['missing'])}")

# ---------------- 评测报告 ----------------
with tab_eval:
    report_path = ROOT / "eval" / "REPORT.md"
    if report_path.exists():
        st.markdown(report_path.read_text(encoding="utf-8"))
    else:
        st.info("尚未生成报告，请在项目根目录执行：python eval.py")

# ---------------- 审计记录 ----------------
with tab_audit:
    rows = audit.recent(15)
    if rows:
        st.dataframe(
            [
                {"时间": r["time"], "操作人": r["actor"], "动作": r["action"],
                 "输入": json.dumps(r["payload"], ensure_ascii=False)[:80],
                 "耗时(ms)": r["latency_ms"]}
                for r in rows
            ],
            width="stretch",
        )
        st.caption(f"审计库位置：{audit.DB_PATH}")
    else:
        st.info("暂无记录。先在上面问一个问题试试。")

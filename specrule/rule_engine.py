"""合规判定引擎。

核心原则：判定结果必须可复现、可追溯。每条结论都来自一条显式规则 + 一条条文号，
而不是"大模型觉得没问题"。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from .units import format_quantity, parse_quantity

GRADE_RE = re.compile(r"^[Cc]\s*(\d{2,3})$")


def parse_grade(value: Any) -> Optional[int]:
    if value is None:
        return None
    m = GRADE_RE.match(str(value).strip().replace("等级", "").replace("混凝土", ""))
    return int(m.group(1)) if m else None


def _apply_when(rule: Dict[str, Any], params: Dict[str, Any]) -> bool:
    """规则的适用条件：条件参数缺失即视为"不适用"，跳过该规则。

    这样处理的原因：条件参数（如结构类型、环境类别）决定了一条规则能不能判，
    缺失时强行判会得到一堆"需复核"，把真实结论淹没。
    被跳过的规则会单独记录在 result['skipped'] 里，供界面提示用户补齐参数。
    """
    for key, expected in (rule.get("when") or {}).items():
        actual = params.get(key)
        if actual is None or str(actual).strip() == "":
            return False
        if str(actual).strip() != str(expected).strip():
            return False
    # 任一命中即可（如"高速或一级公路"）
    for key, candidates in (rule.get("when_any") or {}).items():
        actual = params.get(key)
        if actual is None or str(actual).strip() == "":
            return False
        if str(actual).strip() not in [str(c).strip() for c in candidates]:
            return False
    return True


def _eval_one(rule: Dict[str, Any], params: Dict[str, Any]) -> Dict[str, Any]:
    """单条规则求值，返回 status/actual/expected/note。"""
    rtype = rule["type"]
    unit = rule.get("unit", "")
    base = {"rule_id": rule["id"], "name": rule["name"], "clause": rule.get("clause"), "spec": rule.get("spec")}

    if rtype == "grade_min":
        raw = params.get(rule["params"][0])
        got, need = parse_grade(raw), parse_grade(rule["threshold"])
        if got is None:
            return {**base, "status": "review", "actual": raw, "expected": rule["threshold"], "note": "混凝土强度等级缺失或无法识别"}
        if need is None:
            return {**base, "status": "review", "actual": raw, "expected": rule["threshold"], "note": "规则阈值配置异常"}
        ok = got >= need
        return {
            **base,
            "status": "pass" if ok else "fail",
            "actual": str(raw),
            "expected": f"不低于 {rule['threshold']}",
            "note": "" if ok else f"实际 {raw}，低于最低要求 {rule['threshold']}",
        }

    if rtype in ("numeric_min", "numeric_max"):
        raw = params.get(rule["params"][0])
        parsed = parse_quantity(raw, unit)
        if not parsed["ok"]:
            return {**base, "status": "review", "actual": raw, "expected": _fmt_threshold(rule), "note": parsed["note"]}
        value = parsed["value"]
        threshold = float(rule["threshold"])
        ok = value >= threshold if rtype == "numeric_min" else value <= threshold
        note = parsed["note"]
        if not ok:
            note = (note + "；" if note else "") + (
                f"实际 {format_quantity(value, unit)}，"
                + ("低于下限 " if rtype == "numeric_min" else "超过上限 ")
                + format_quantity(threshold, unit)
            )
        return {
            **base,
            "status": "pass" if ok else "fail",
            "actual": format_quantity(value, unit),
            "expected": ("不低于 " if rtype == "numeric_min" else "不超过 ") + format_quantity(threshold, unit),
            "note": note,
        }

    if rtype == "enum_allow":
        raw = params.get(rule["params"][0])
        if raw is None or str(raw).strip() == "":
            return {**base, "status": "review", "actual": raw, "expected": "、".join(rule["values"]), "note": "参数缺失"}
        ok = str(raw).strip() in rule["values"]
        return {
            **base,
            "status": "pass" if ok else "fail",
            "actual": str(raw),
            "expected": "应为 " + "、".join(rule["values"]),
            "note": "" if ok else f"实际为 {raw}，不满足该规则的适用要求",
        }

    if rtype == "advisory_if":
        # 触发型条款：达到阈值即提示"需专项复核"，而不是判定不合规
        raw = params.get(rule["params"][0])
        parsed = parse_quantity(raw, unit)
        if not parsed["ok"]:
            return {**base, "status": "review", "actual": raw, "expected": _fmt_threshold(rule), "note": parsed["note"]}
        value = parsed["value"]
        threshold = float(rule["threshold"])
        ops = {">=": value >= threshold, ">": value > threshold, "<=": value <= threshold, "<": value < threshold}
        triggered = ops.get(rule.get("op", ">="), False)
        display = format_quantity(value, unit)
        if triggered:
            return {
                **base,
                "status": "review",
                "actual": display,
                "expected": f"触发条件：{rule.get('op', '>=')} {format_quantity(threshold, unit)}",
                "note": rule.get("advice", "达到该条款适用范围，需人工复核"),
            }
        return {
            **base,
            "status": "pass",
            "actual": display,
            "expected": f"未达到触发条件（{rule.get('op', '>=')} {format_quantity(threshold, unit)}）",
            "note": "",
        }

    return {**base, "status": "review", "actual": params.get(rule["params"][0]), "expected": "—", "note": f"未知规则类型 {rtype}"}


def _fmt_threshold(rule: Dict[str, Any]) -> str:
    prefix = "不低于" if rule["type"] == "numeric_min" else "不超过"
    return f"{prefix} {rule['threshold']}{rule.get('unit', '')}"


def evaluate(
    params: Dict[str, Any],
    rules: List[Dict[str, Any]],
    clause_map: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """执行全部规则，返回结论 + 逐条明细。"""
    items: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    for rule in rules:
        # 规则需要的被校验参数缺失 -> 该规则无从判定，跳过并登记，而不是判成"需复核"
        missing_params = [p for p in rule.get("params", []) if params.get(p) in (None, "")]
        if missing_params:
            skipped.append({"rule_id": rule["id"], "name": rule["name"], "missing": missing_params})
            continue
        if not _apply_when(rule, params):
            missing = [
                k
                for k in list((rule.get("when") or {}).keys()) + list((rule.get("when_any") or {}).keys())
                if params.get(k) in (None, "")
            ]
            if missing:
                skipped.append({"rule_id": rule["id"], "name": rule["name"], "missing": missing})
            continue
        result = _eval_one(rule, params)
        if result["status"] == "fail" and rule.get("severity", "hard") == "advisory":
            result["status"] = "review"
            result["note"] = (result["note"] + "；" if result["note"] else "") + "属建议性条款，需设计人员复核"
        if clause_map and result.get("clause"):
            clause = clause_map.get((result["spec"], result["clause"]))
            if clause:
                result["clause_text"] = clause.text
        items.append(result)

    hard_fail = any(i["status"] == "fail" for i in items)
    review = any(i["status"] == "review" for i in items)
    if hard_fail:
        verdict, code = "不合规", "fail"
    elif review:
        verdict, code = "需人工复核", "review"
    elif not items:
        verdict, code = "需人工复核", "review"
    else:
        verdict, code = "合规", "pass"

    return {
        "verdict": verdict,
        "code": code,
        "counts": {
            "pass": sum(1 for i in items if i["status"] == "pass"),
            "fail": sum(1 for i in items if i["status"] == "fail"),
            "review": sum(1 for i in items if i["status"] == "review"),
        },
        "items": items,
        "skipped": skipped,
    }

"""工程量的单位与量纲校验。

为什么单独做一个模块：
工程上大量"不合规"其实不是取值不满足规范，而是单位填错了（把 35mm 填成 35cm、
把 MPa 当成 kN/mm²）。纯大模型无法可靠识别，必须靠显式量纲表。这是本项目的差异化点之一。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

# 单位 -> (量纲, 换算到基准单位的系数)
_UNITS: Dict[str, Tuple[str, float]] = {
    "m": ("length", 1.0),
    "米": ("length", 1.0),
    "cm": ("length", 0.01),
    "厘米": ("length", 0.01),
    "mm": ("length", 0.001),
    "毫米": ("length", 0.001),
    "km": ("length", 1000.0),
    "千米": ("length", 1000.0),
    "mpa": ("pressure", 1.0),
    "兆帕": ("pressure", 1.0),
    "kpa": ("pressure", 0.001),
    "千帕": ("pressure", 0.001),
    "kn": ("force", 1.0),
    "千牛": ("force", 1.0),
    "%": ("ratio", 1.0),
    "年": ("year", 1.0),
    "a": ("year", 1.0),
    "度": ("dimensionless", 1.0),
    "级": ("dimensionless", 1.0),
}

_QUANTITY_RE = re.compile(
    r"^\s*([-+]?\d+(?:\.\d+)?)\s*([a-zA-Z%米厘毫千米兆帕克吨个度级]*)\s*$"
)

# 不需要单位的枚举/等级类参数
NO_UNIT_PARAMS = {"load_class", "struct_type", "env_class", "road_class", "concrete_grade"}


def parse_quantity(raw: Any, expected_unit: str) -> Dict[str, Any]:
    """把用户输入解析为期望单位下的数值。

    返回：
      ok       是否可用于判定（量纲冲突时为 False）
      value    换算后的数值
      note     给用户看的说明（用于"单位疑似填错"的提示）
    """
    if raw is None or raw == "":
        return {"ok": False, "value": None, "note": "参数缺失"}

    m = _QUANTITY_RE.match(str(raw))
    if not m:
        return {"ok": False, "value": None, "note": f"无法解析的数值：{raw}"}

    value = float(m.group(1))
    unit = m.group(2).strip()

    if not unit:
        return {"ok": True, "value": value, "note": f"未标注单位，按 {expected_unit or '无量纲'} 处理"}

    key = unit.lower()
    if key not in _UNITS:
        return {"ok": False, "value": None, "note": f"未知单位「{unit}」"}

    dim, factor = _UNITS[key]
    exp_dim, exp_factor = _UNITS.get(expected_unit.lower() if expected_unit else "", (None, 1.0))

    if expected_unit and exp_dim is None:
        return {"ok": True, "value": value, "note": f"{expected_unit} 为无量纲参数，忽略单位「{unit}」"}

    if expected_unit and dim != exp_dim:
        return {
            "ok": False,
            "value": None,
            "note": f"量纲冲突：输入为{unit}（{dim}），规则要求{expected_unit}（{exp_dim}）",
        }

    converted = value * factor / exp_factor
    if factor != exp_factor:
        return {
            "ok": True,
            "value": converted,
            "note": f"已做单位换算：{raw} → {round(converted, 4)}{expected_unit}",
            "unit_warning": True,
        }
    return {"ok": True, "value": converted, "note": ""}


def format_quantity(value: Optional[float], unit: str) -> str:
    if value is None:
        return "—"
    txt = f"{value:.4f}".rstrip("0").rstrip(".")
    return f"{txt}{unit}" if unit else txt

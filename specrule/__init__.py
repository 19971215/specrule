"""SpecRule 规尺 —— 路桥设计规范智能审查引擎。

纯标准库实现，不依赖任何第三方包即可运行。
"""

__version__ = "0.1.0"

from .models import Clause, load_clauses, load_rules  # noqa: F401

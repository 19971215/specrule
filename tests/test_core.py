"""核心逻辑单元测试：python -m unittest discover -s tests -v"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from specrule.index import build_index  # noqa: E402
from specrule.models import load_clauses, load_rules  # noqa: E402
from specrule.parse_spec import split_clauses  # noqa: E402
from specrule.qa import answer  # noqa: E402
from specrule.rule_engine import evaluate, parse_grade  # noqa: E402
from specrule.units import parse_quantity  # noqa: E402


class TestUnits(unittest.TestCase):
    def test_cm_to_mm(self):
        r = parse_quantity("4.2cm", "mm")
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["value"], 42.0)
        self.assertIn("换算", r["note"])

    def test_m_to_mm(self):
        r = parse_quantity("0.028m", "mm")
        self.assertAlmostEqual(r["value"], 28.0)

    def test_dimension_conflict(self):
        r = parse_quantity("30MPa", "mm")
        self.assertFalse(r["ok"])
        self.assertIn("量纲冲突", r["note"])

    def test_unitless(self):
        r = parse_quantity("35", "mm")
        self.assertTrue(r["ok"])
        self.assertEqual(r["value"], 35.0)


class TestGrades(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_grade("C40"), 40)
        self.assertEqual(parse_grade("c30"), 30)
        self.assertIsNone(parse_grade("M30"))


class TestRuleEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()
        cls.clauses = load_clauses()
        cls.clause_map = {(c.spec, c.clause_id): c for c in cls.clauses}

    def run_eval(self, params):
        return evaluate(params, self.rules, self.clause_map)

    def test_prestressed_c40_pass(self):
        self.assertEqual(self.run_eval({"struct_type": "预应力混凝土", "concrete_grade": "C40"})["code"], "pass")

    def test_prestressed_c35_fail(self):
        r = self.run_eval({"struct_type": "预应力混凝土", "concrete_grade": "C35"})
        self.assertEqual(r["code"], "fail")
        self.assertEqual(r["items"][0]["clause"], "6.1.2")

    def test_highway_load_fail(self):
        r = self.run_eval({"road_class": "高速", "load_class": "公路-II级"})
        self.assertEqual(r["code"], "fail")

    def test_cover_unit_conversion(self):
        r = self.run_eval({"env_class": "II类", "cover": "4.2cm"})
        self.assertEqual(r["code"], "pass")

    def test_missing_env_is_skipped_not_review(self):
        r = self.run_eval({"struct_type": "钢筋混凝土", "concrete_grade": "C35"})
        self.assertEqual(r["code"], "pass")
        self.assertTrue(any(s["rule_id"] == "R-D62-03" for s in r["skipped"]))


class TestRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = build_index(load_clauses(), use_dense=False)

    def top3(self, q):
        return [f"{r['clause'].spec}|{r['clause'].clause_id}" for r in self.index.search(q, k=3)]

    def test_design_life(self):
        self.assertIn("JTG D60-2015|3.1.1", self.top3("特大桥的设计使用年限是多少年"))

    def test_protective_layer(self):
        self.assertIn("JTG D62-2018|6.2.1", self.top3("最外层钢筋的保护层厚度按环境类别如何取值"))

    def test_out_of_scope_refused(self):
        r = answer("沥青混合料摊铺温度应控制在多少", self.index, use_llm=False)
        self.assertTrue(r["refused"])

    def test_synonym_bridges_colloquial(self):
        # "钢筋外面那层混凝土" 经同义词表映射到 "保护层厚度"
        self.assertIn("JTG D62-2018|6.2.1", self.top3("钢筋外面那层混凝土至少要留多厚"))

    def test_adjacent_domain_refused(self):
        # 领域相邻但本库不覆盖，必须拒答
        r = answer("钻孔灌注桩的泥浆比重控制在多少", self.index, use_llm=False)
        self.assertTrue(r["refused"])


class TestParseSpec(unittest.TestCase):
    def test_split(self):
        text = """第3章 总体设计
3.1.1 设计使用年限
特大桥、大桥、中桥为100年，小桥为50年。
3.1.2 设计基准期
桥梁结构的设计基准期宜采用100年。
"""
        clauses = split_clauses(text, "TEST-2024")
        self.assertEqual(len(clauses), 2)
        self.assertEqual(clauses[0]["clause_id"], "3.1.1")
        self.assertIn("100年", clauses[0]["text"])
        self.assertEqual(clauses[0]["chapter"], "第3章 总体设计")


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""报告组装模块单元测试"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.report_builder import build_report, _parse_contrib, _parse_terms


class TestParseContrib(unittest.TestCase):
    """贡献解析测试"""

    def test_string_format(self):
        import json
        contrib = json.dumps([
            {"content": "提出了Transformer架构", "en": "Transformer Architecture"},
            {"content": "验证了自注意力有效性", "en": "Self-Attention"},
        ])
        result = _parse_contrib(contrib)
        self.assertIsInstance(result, list)
        self.assertGreaterEqual(len(result), 2)
        self.assertIn("content", result[0])

    def test_list_format(self):
        contrib = [
            {"content": "提出了Transformer架构", "en": "Transformer Architecture"},
            {"content": "验证了自注意力有效性", "en": "Self-Attention"},
        ]
        result = _parse_contrib(contrib)
        self.assertEqual(len(result), 2)
        self.assertIn("Transformer Architecture", result[0]["en"])

    def test_json_string(self):
        import json
        contrib = json.dumps([
            {"content": "提出了Transformer架构", "en": "Transformer Architecture"},
        ])
        result = _parse_contrib(contrib)
        self.assertEqual(len(result), 1)


class TestParseTerms(unittest.TestCase):
    """术语解析测试"""

    def test_string_format(self):
        import json
        terms = json.dumps([
            {"term": "Attention", "explanation": "注意力机制"},
            {"term": "Transformer", "explanation": "基于自注意力的架构"},
        ])
        result = _parse_terms(terms)
        self.assertIsInstance(result, list)
        self.assertEqual(len(result), 2)
        self.assertIn("term", result[0])
        self.assertIn("explanation", result[0])

    def test_list_format(self):
        terms = [
            {"term": "Attention", "explanation": "注意力机制"},
            {"term": "Transformer", "explanation": "基于自注意力的架构"},
        ]
        result = _parse_terms(terms)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["term"], "Attention")

    def test_empty(self):
        result = _parse_terms("")
        self.assertEqual(result, [])


class TestBuildReport(unittest.TestCase):
    """报告组装测试"""

    def test_basic_report(self):
        report = build_report(
            title="Attention Is All You Need",
            author="Vaswani et al.",
            year="2017",
            venue="NeurIPS",
            summary="本文提出了Transformer架构...",
            contrib="1. 提出了Transformer架构 (Transformer Architecture)",
            method="基于自注意力机制的编码器-解码器结构",
            pros_cons="优点：并行化训练\n局限：计算复杂度",
            terms="Attention | 注意力机制",
        )
        self.assertIn("Attention Is All You Need", report)
        self.assertIn("2017", report)
        self.assertIn("NeurIPS", report)
        self.assertIn("中文摘要", report)
        self.assertIn("核心贡献", report)
        self.assertIn("方法框架", report)
        self.assertIn("优缺点分析", report)
        self.assertIn("术语表", report)


if __name__ == "__main__":
    unittest.main()

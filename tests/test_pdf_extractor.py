# -*- coding: utf-8 -*-
"""PDF 提取模块单元测试"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.pdf_extractor import extract_pdf_text, clean_text


class TestCleanText(unittest.TestCase):
    """文本清洗测试"""

    def test_remove_references(self):
        text = (
            "Introduction\nThis is a paper.\n\n"
            "References\n[1] Some paper.\n[2] Another.\n"
        )
        result = clean_text(text)
        self.assertNotIn("References", result)
        self.assertNotIn("[1] Some paper", result)
        self.assertIn("This is a paper", result)

    def test_merge_hyphenated_words(self):
        text = "The representa-\ntion learning"
        result = clean_text(text)
        self.assertIn("representation", result)

    def test_remove_page_numbers(self):
        text = "Abstract text.\n1\n\nIntroduction text.\n2\n"
        result = clean_text(text)
        self.assertNotIn("\n1\n", result)
        self.assertIn("Abstract text", result)

    def test_normalize_whitespace(self):
        text = "Hello\n\n\n\nWorld"
        result = clean_text(text)
        self.assertIn("Hello", result)
        self.assertIn("World", result)

    def test_remove_citation_brackets(self):
        text = "This is a claim [1, 2, 3] and another [4]."
        result = clean_text(text)
        self.assertNotIn("[1, 2, 3]", result)
        self.assertNotIn("[4]", result)

    def test_empty_text(self):
        result = clean_text("")
        self.assertEqual(result, "")

    def test_all_whitespace(self):
        result = clean_text("   \n\n   \n   ")
        self.assertEqual(result, "")


class TestPDFExtraction(unittest.TestCase):
    """PDF 提取测试（需要测试 PDF 文件）"""

    def test_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            extract_pdf_text("nonexistent.pdf")

    def test_not_a_pdf(self):
        tmp_path = os.path.join(os.path.dirname(__file__), "test_data", "not_pdf.txt")
        os.makedirs(os.path.dirname(tmp_path), exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write("hello")
        try:
            result = extract_pdf_text(tmp_path)
            self.assertIsInstance(result, str)
        finally:
            os.remove(tmp_path)


if __name__ == "__main__":
    unittest.main()

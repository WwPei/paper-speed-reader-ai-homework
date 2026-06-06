# -*- coding: utf-8 -*-
"""
论文分析报告组装模块
将 LLM 分析结果按项目计划第四章模板组装为结构化 Markdown 报告。
"""

import json
from datetime import datetime
from typing import List, Union

from src.config import MAX_PAPER_CHARS


def build_report(
    title: str,
    author: str,
    year: str,
    venue: str,
    summary: str,
    contrib: Union[str, List[dict], dict],
    method: str,
    pros_cons: str,
    terms: Union[str, List[dict], dict],
) -> str:
    """将论文分析结果组装为完整的 Markdown 报告。

    按照项目计划第四章模板，组装包含以下章节的 Markdown 报告：
    1. 论文元信息
    2. 中文摘要
    3. 核心贡献
    4. 方法框架梳理
    5. 优缺点分析
    6. 关键术语表

    Args:
        title: 论文标题。
        author: 作者（如有多位，用逗号分隔）。
        year: 发表年份。
        venue: 发表会议/期刊名称。
        summary: 中文摘要文本（LLM 生成）。
        contrib: 核心贡献，支持三种格式：
            - JSON 字符串：'{"contributions": [...]}'
            - Python 列表：[{"cn": "...", "en": "..."}, ...]
            - Python 字典：{"contributions": [...]}
        method: 方法框架的 Markdown 文本（LLM 生成）。
        pros_cons: 优缺点分析的 Markdown 文本（LLM 生成）。
        terms: 关键术语，支持三种格式：
            - JSON 字符串：'{"terms": [...]}'
            - Python 列表：[{"term": "...", ...}, ...]
            - Python 字典：{"terms": [...]}

    Returns:
        完整的 Markdown 报告字符串。
    """
    # ---------- 解析 contrib ----------
    contrib_list = _parse_contrib(contrib)

    # ---------- 解析 terms ----------
    terms_list = _parse_terms(terms)

    # ---------- 组装报告 ----------
    report_lines: List[str] = []

    # ========== 报告头部 ==========
    report_lines.append(f"# 论文速读报告")
    report_lines.append("")
    report_lines.append(f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    report_lines.append("")
    report_lines.append("---")
    report_lines.append("")

    # ========== 第一章：论文元信息 ==========
    report_lines.append("## 一、论文信息")
    report_lines.append("")
    report_lines.append(f"| 字段 | 内容 |")
    report_lines.append(f"|------|------|")
    report_lines.append(f"| **标题** | {title} |")
    report_lines.append(f"| **作者** | {author} |")
    report_lines.append(f"| **发表年份** | {year} |")
    report_lines.append(f"| **发表会议/期刊** | {venue} |")
    report_lines.append("")

    # ========== 第二章：中文摘要 ==========
    report_lines.append("## 二、中文摘要")
    report_lines.append("")
    report_lines.append(_normalize_text(summary) if summary else "（摘要暂未生成）")
    report_lines.append("")

    # ========== 第三章：核心贡献 ==========
    report_lines.append("## 三、核心贡献")
    report_lines.append("")
    if contrib_list:
        for i, c in enumerate(contrib_list, 1):
            cn_text = c.get("cn", c.get("中文", ""))
            en_text = c.get("en", c.get("英文", ""))
            report_lines.append(f"**贡献 {i}**")
            report_lines.append(f"- 中文：{cn_text}")
            report_lines.append(f"- English：{en_text}")
            report_lines.append("")
    else:
        report_lines.append("（核心贡献暂未提取）")
        report_lines.append("")

    # ========== 第四章：方法框架梳理 ==========
    report_lines.append("## 四、方法框架梳理")
    report_lines.append("")
    report_lines.append(_normalize_text(method) if method else "（方法梳理暂未完成）")
    report_lines.append("")

    # ========== 第五章：优缺点分析 ==========
    report_lines.append("## 五、优缺点分析")
    report_lines.append("")
    report_lines.append(_normalize_text(pros_cons) if pros_cons else "（优缺点分析暂未完成）")
    report_lines.append("")

    # ========== 第六章：关键术语表 ==========
    report_lines.append("## 六、关键术语表")
    report_lines.append("")
    if terms_list:
        report_lines.append("| 术语 | 全称 | 中文解释 | 重要度 |")
        report_lines.append("|------|------|----------|--------|")
        for t in terms_list:
            term = t.get("term", "")
            full_name = t.get("full_name", t.get("fullName", term))
            explanation = t.get("explanation", "")
            importance = t.get("importance", "一般")
            report_lines.append(
                f"| **{term}** | {full_name} | {explanation} | {importance} |"
            )
        report_lines.append("")
    else:
        report_lines.append("（关键术语暂未提取）")
        report_lines.append("")

    # ========== 报告尾部 ==========
    report_lines.append("---")
    report_lines.append("")
    report_lines.append(
        f"> 本报告由论文速读器自动生成，分析文本截取上限为 "
        f"{MAX_PAPER_CHARS} 字符。"
    )

    return "\n".join(report_lines)


def _parse_contrib(
    contrib: Union[str, List[dict], dict],
) -> List[dict]:
    """解析核心贡献数据，统一返回列表格式。

    支持三种输入格式：
    - JSON 字符串
    - 字典（含 contributions 键）
    - 列表

    Args:
        contrib: 核心贡献数据。

    Returns:
        标准化的贡献字典列表。
    """
    if isinstance(contrib, str):
        try:
            parsed = json.loads(contrib)
        except (json.JSONDecodeError, TypeError):
            return []
        return _parse_contrib(parsed)
    if isinstance(contrib, dict):
        return contrib.get("contributions", [])
    if isinstance(contrib, list):
        return contrib
    return []


def _parse_terms(
    terms: Union[str, List[dict], dict],
) -> List[dict]:
    """解析关键术语数据，统一返回列表格式。

    支持三种输入格式：
    - JSON 字符串
    - 字典（含 terms 键）
    - 列表

    Args:
        terms: 关键术语数据。

    Returns:
        标准化的术语字典列表。
    """
    if isinstance(terms, str):
        try:
            parsed = json.loads(terms)
        except (json.JSONDecodeError, TypeError):
            return []
        return _parse_terms(parsed)
    if isinstance(terms, dict):
        return terms.get("terms", [])
    if isinstance(terms, list):
        return terms
    return []


def _normalize_text(text: str) -> str:
    """规范化文本：去除首尾空白，确保以空行结尾。

    Args:
        text: 原始文本。

    Returns:
        规范化后的文本。
    """
    return text.strip()

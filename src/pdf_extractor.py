"""
PDF 文本提取与清洗模块

功能：
- 使用 PyMuPDF (fitz) 解析 PDF 文件
- 逐页提取文本内容
- 对提取的文本进行清洗、规范化处理

依赖：PyMuPDF (pip install PyMuPDF)
"""

import re
import os
from typing import Optional

# fitz 是 PyMuPDF 的模块名
try:
    import fitz  # type: ignore
except ImportError:
    fitz = None  # 延迟报错，仅在调用时抛出


def _check_fitz_available() -> None:
    """检查 PyMuPDF 是否已安装，未安装则抛出 ImportError。"""
    if fitz is None:
        raise ImportError(
            "PyMuPDF (fitz) 未安装，请运行: pip install PyMuPDF"
        )


def extract_pdf_text(pdf_path: str) -> str:
    """打开 PDF 文件并逐页提取文本内容。

    Args:
        pdf_path: PDF 文件的绝对或相对路径。

    Returns:
        整个 PDF 文档的文本内容字符串。

    Raises:
        FileNotFoundError: 指定的 PDF 文件不存在。
        ValueError: 文件不是有效的 PDF 格式或无法打开。
        ImportError: PyMuPDF 未安装。
    """
    _check_fitz_available()

    # ---- 文件存在性检查 ----
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(f"PDF 文件不存在: {pdf_path}")

    if not os.path.isfile(pdf_path):
        raise FileNotFoundError(f"路径不是一个有效的文件: {pdf_path}")

    # ---- 打开 PDF ----
    try:
        doc: fitz.Document = fitz.open(pdf_path)  # type: ignore
    except Exception as e:
        raise ValueError(
            f"无法打开 PDF 文件，可能已损坏或格式不兼容: {pdf_path}\n原始错误: {e}"
        ) from e

    # ---- 逐页提取文本 ----
    all_text_parts: list[str] = []
    try:
        for page_num in range(len(doc)):
            page: fitz.Page = doc[page_num]
            page_text: str = page.get_text("text")  # 以纯文本模式提取
            if page_text.strip():
                all_text_parts.append(page_text)
    finally:
        doc.close()

    if not all_text_parts:
        raise ValueError(f"PDF 文件中未提取到任何文本内容: {pdf_path}")

    raw_text: str = "\n".join(all_text_parts)
    return raw_text


# ---------------------------------------------------------------------------
#  文本清洗常量
# ---------------------------------------------------------------------------
# 参考文献章节常见标题模式（用于截断尾部引用列表）
_REFERENCE_HEADING_PATTERNS: list[str] = [
    r"\n[Rr][Ee][Ff][Ee][Rr][Ee][Nn][Cc][Ee][Ss]\s*\n",
    r"\n[Bb][Ii][Bb][Ll][Ii][Oo][Gg][Rr][Aa][Pp][Hh][Yy]\s*\n",
    r"\n参考文献\s*\n",
    r"\n引用文献\s*\n",
    r"\n\*+\s*\n\s*\*+\s*\n",  # 分隔线形式
]

# 参考文献条目模式（[1] Author, ... 或 [1,2,3] 等引用标记）
_REF_CITATION_PATTERN: re.Pattern = re.compile(
    r"\[\s*\d+(?:\s*[,;\-]\s*\d+)*\s*\]"
)

# 期刊/会议版权声明
_COPYRIGHT_PATTERN: re.Pattern = re.compile(
    r"©\s*\d{4}.*?(?=\n\n|\Z)", re.IGNORECASE | re.DOTALL
)

# 页眉页脚常见模式（页码、会议名缩写等）
_HEADER_FOOTER_PATTERNS: list[re.Pattern] = [
    re.compile(r"^\s*\d+\s*$", re.MULTILINE),           # 单独一行的数字（页码）
    re.compile(r"^arXiv:[\d\.]+v\d+.*$", re.MULTILINE),  # arXiv ID 行
]


def clean_text(text: str) -> str:
    """对提取的 PDF 文本进行清洗和规范化。

    清洗步骤：
    1. 截断参考文献之后的内容
    2. 移除页眉页脚（页码、arXiv ID 等）
    3. 合并因换行而截断的英文单词（行尾连字符）
    4. 清理引用标记（[1]、[2,3] 等）
    5. 移除版权声明
    6. 规范化空白字符和多余换行

    Args:
        text: 原始 PDF 提取文本。

    Returns:
        清洗后的规范化文本。
    """
    if not text:
        return ""

    # ---- Step 1: 在最后一个参考文献标题处截断 ----
    text = _truncate_at_references(text)

    # ---- Step 2: 移除页眉页脚模式 ----
    for pattern in _HEADER_FOOTER_PATTERNS:
        text = pattern.sub("", text)

    # ---- Step 3: 合并行尾连字符断词 ----
    # 例如: "representa-\ntion" -> "representation"
    text = re.sub(r"([a-zA-Z])-\n\s*([a-zA-Z])", r"\1\2", text)

    # ---- Step 4: 清理内联引用标记 [1], [2,3,4], [1-3] ----
    text = _REF_CITATION_PATTERN.sub("", text)

    # ---- Step 5: 移除版权声明 ----
    text = _COPYRIGHT_PATTERN.sub("", text)

    # ---- Step 6: 规范化空白 ----
    # 将连续 3 个及以上的换行压缩为 2 个
    text = re.sub(r"\n{3,}", "\n\n", text)
    # 去除行首行尾多余空白
    text = text.strip()
    # 将行内多个空格压缩为单个
    lines: list[str] = text.split("\n")
    cleaned_lines: list[str] = [
        re.sub(r"[ \t]{2,}", " ", line).strip() for line in lines
    ]
    text = "\n".join(cleaned_lines)
    # 移除真正的空行（只有空白字符的行）
    text = re.sub(r"\n[ \t]*\n", "\n\n", text)

    return text


def _truncate_at_references(text: str) -> str:
    """在参考文献章节起始位置截断文本。

    从后往前查找参考文献标题，保留标题之前的内容。
    这样可移除论文末尾的参考文献列表，减少 Token 消耗。

    Args:
        text: 完整文本。

    Returns:
        截断后的文本（保留参考文献标题之前的内容）。
    """
    best_pos: Optional[int] = None

    for pattern in _REFERENCE_HEADING_PATTERNS:
        # 从后往前找最后一个参考文献标题
        matches = list(re.finditer(pattern, text))
        if matches:
            last_match = matches[-1]
            pos: int = last_match.start()
            # 取最靠后的位置
            if best_pos is None or pos > best_pos:
                best_pos = pos

    if best_pos is not None:
        return text[:best_pos].rstrip()

    return text

"""
DeepSeek API 论文分析模块

功能：
- 封装 DeepSeek API 调用（兼容 OpenAI Chat Completions 格式）
- 含自动重试、超时、异常处理
- 论文章节结构识别
- 多维度并行分析（摘要、贡献、方法、优缺点、术语）
- 追问模式

依赖：requests, config.py, prompts.py
"""

import json
import time
import logging
from typing import Optional, Any
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from src.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    MAX_PAPER_CHARS,
    API_TIMEOUT,
    MAX_RETRIES,
)
from src.prompts import (
    CHAP_DETECT_PROMPT,
    SUMMARY_PROMPT,
    CONTRIB_PROMPT,
    METHOD_PROMPT,
    PROS_CONS_PROMPT,
    TERMS_PROMPT,
    QA_PROMPT,
)

# ---------------------------------------------------------------------------
# 日志配置
# ---------------------------------------------------------------------------
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 模型映射
# ---------------------------------------------------------------------------
# Flash 模型：用于普通分析任务（速度快、成本低）
FLASH_MODEL: str = "deepseek-v4-flash"
# Pro 模型：用于深度推理任务（如优缺点分析）
PRO_MODEL: str = "deepseek-v4-pro"


# ============================================================================
# 核心 API 调用
# ============================================================================

class DeepSeekAPIError(Exception):
    """DeepSeek API 调用异常。"""

    def __init__(self, message: str, status_code: Optional[int] = None) -> None:
        super().__init__(message)
        self.status_code: Optional[int] = status_code


def call_deepseek(
    prompt: str,
    model: str = "deepseek-chat",
    system_prompt: Optional[str] = None,
) -> str:
    """调用 DeepSeek API（兼容 OpenAI Chat Completions 格式）。

    内置自动重试机制：遇到网络错误或 5xx 服务端错误时，
    采用指数退避策略最多重试 MAX_RETRIES 次。

    Args:
        prompt: 用户消息内容。
        model: 模型名称，默认为 "deepseek-chat"。
        system_prompt: 可选的系统级提示词。

    Returns:
        API 返回的文本响应内容。

    Raises:
        DeepSeekAPIError: API 调用失败（含状态码信息）。
        ValueError: API Key 未配置。
    """
    if not DEEPSEEK_API_KEY:
        raise ValueError("DEEPSEEK_API_KEY 未配置，请在 .env 或环境变量中设置。")

    # ---- 构造请求 ----
    url: str = f"{DEEPSEEK_BASE_URL}/v1/chat/completions"
    headers: dict[str, str] = {
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
    }

    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 4096,
    }

    # 显式用 UTF-8 编码请求体，避免 latin-1 编码错误
    body_bytes: bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    # ---- 带重试的请求 ----
    last_error: Optional[Exception] = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info(
                "DeepSeek API 调用 [%s] 第 %d/%d 次尝试",
                model,
                attempt,
                MAX_RETRIES,
            )
            resp: requests.Response = requests.post(
                url,
                headers=headers,
                data=body_bytes,
                timeout=API_TIMEOUT,
            )

            if resp.status_code == 200:
                data: dict[str, Any] = resp.json()
                choices: list[dict[str, Any]] = data.get("choices", [])
                if not choices:
                    raise DeepSeekAPIError(
                        "API 返回空 choices 列表", resp.status_code
                    )
                content: str = choices[0].get("message", {}).get("content", "")
                logger.info("DeepSeek API 调用成功，返回 %d 字符", len(content))
                return content

            # ---- 非 200 响应处理 ----
            error_detail: str = _extract_error_detail(resp)
            if resp.status_code == 429:
                # 速率限制：等待后重试
                wait_sec: float = min(2 ** attempt, 30)
                logger.warning(
                    "速率限制 (429)，等待 %.0f 秒后重试...", wait_sec
                )
                time.sleep(wait_sec)
                last_error = DeepSeekAPIError(
                    f"速率限制 (429): {error_detail}", resp.status_code
                )
                continue

            if resp.status_code >= 500:
                # 服务端错误：等待后重试
                wait_sec = min(2 ** attempt, 30)
                logger.warning(
                    "服务端错误 (%d)，等待 %.0f 秒后重试...",
                    resp.status_code,
                    wait_sec,
                )
                time.sleep(wait_sec)
                last_error = DeepSeekAPIError(
                    f"服务端错误 ({resp.status_code}): {error_detail}",
                    resp.status_code,
                )
                continue

            # 4xx（非 429）不重试
            raise DeepSeekAPIError(
                f"API 请求失败 ({resp.status_code}): {error_detail}",
                resp.status_code,
            )

        except requests.exceptions.Timeout:
            logger.warning("请求超时，第 %d 次尝试", attempt)
            last_error = DeepSeekAPIError(
                f"请求超时（{API_TIMEOUT}秒）"
            )
            continue
        except requests.exceptions.ConnectionError as e:
            logger.warning("连接错误: %s，第 %d 次尝试", e, attempt)
            last_error = DeepSeekAPIError(f"连接错误: {e}")
            time.sleep(min(2 ** attempt, 30))
            continue

    # 所有重试已用尽
    raise DeepSeekAPIError(
        f"API 调用失败，已重试 {MAX_RETRIES} 次。最后错误: {last_error}"
    )


def _extract_error_detail(resp: requests.Response) -> str:
    """从 API 错误响应中提取详细错误信息。

    Args:
        resp: requests Response 对象。

    Returns:
        错误详情字符串。
    """
    try:
        body: dict[str, Any] = resp.json()
        err: dict[str, Any] = body.get("error", {})
        return err.get("message", resp.text[:500])
    except (ValueError, KeyError):
        return resp.text[:500]


# ============================================================================
# 章节识别
# ============================================================================

def identify_sections(text: str) -> dict[str, Any]:
    """调用 DeepSeek 识别论文的章节结构。

    将论文文本发送给 DeepSeek，使用 CHAP_DETECT_PROMPT 让模型
    输出章节名称、起始偏移量和一句话概述。

    Args:
        text: 论文全文文本。

    Returns:
        包含 "sections" 键的字典：
            {
                "sections": [
                    {
                        "section": "Abstract",
                        "estimated_start": 0,
                        "summary": "本文研究了..."
                    },
                    ...
                ]
            }
        如果解析失败则返回 {"sections": [], "parse_error": "..."}。

    Raises:
        DeepSeekAPIError: API 调用失败。
    """
    truncated: str = _truncate_text(text, MAX_PAPER_CHARS)
    prompt: str = CHAP_DETECT_PROMPT(truncated)

    try:
        response: str = call_deepseek(
            prompt=prompt,
            model=FLASH_MODEL,
            system_prompt="你是一个专业的学术论文结构分析助手。",
        )
    except DeepSeekAPIError:
        raise

    # 解析 JSON 响应
    parsed: list[dict[str, Any]] = _parse_json_response(response)
    if parsed:
        return {"sections": parsed}
    return {"sections": [], "parse_error": "无法解析章节识别结果"}


# ============================================================================
# 完整分析流程
# ============================================================================

def analyze_paper(text: str, title: str = "Unknown") -> dict[str, Any]:
    """对论文进行完整的多维度分析。

    执行流程：
    1. 截断文本至 MAX_PAPER_CHARS
    2. 章节识别（串行）
    3. 并行执行五个分析任务：
       - 摘要总结（Flash 模型）
       - 贡献识别（Flash 模型）
       - 方法总结（Flash 模型）
       - 优缺点分析（Pro 模型，深度推理）
       - 术语提取（Flash 模型）
    4. 汇总所有结果

    Args:
        text: 论文全文文本。
        title: 论文标题，默认为 "Unknown"。

    Returns:
        包含以下键的字典：
        {
            "title": str,
            "sections": list[dict],
            "summary": str,
            "contrib": str,
            "method": str,
            "pros_cons": str,
            "terms": str,
            "errors": list[str],
        }
    """
    # ---- 文本截断 ----
    truncated: str = _truncate_text(text, MAX_PAPER_CHARS)
    logger.info(
        "开始分析论文【%s】，文本长度 %d",
        title,
        len(truncated),
    )

    result: dict[str, Any] = {
        "title": title,
        "sections": [],
        "summary": "",
        "contrib": "",
        "method": "",
        "pros_cons": "",
        "terms": "",
        "errors": [],
    }

    # ---- Step 1: 章节识别（串行，为后续分析提供结构信息） ----
    try:
        sections_data: dict[str, Any] = identify_sections(truncated)
        result["sections"] = sections_data.get("sections", [])
        if sections_data.get("parse_error"):
            result["errors"].append(
                f"章节识别: {sections_data['parse_error']}"
            )
    except Exception as e:
        logger.warning("章节识别失败: %s", e)
        result["errors"].append(f"章节识别失败: {e}")

    # ---- Step 2: 并行分析任务定义 ----
    tasks: dict[str, tuple[str, str, str]] = {
        "summary": (
            SUMMARY_PROMPT(truncated),
            FLASH_MODEL,
            "你是一个专业的学术论文摘要分析助手。",
        ),
        "contrib": (
            CONTRIB_PROMPT(truncated),
            FLASH_MODEL,
            "你是一个专业的学术论文贡献分析助手。",
        ),
        "method": (
            METHOD_PROMPT(truncated),
            FLASH_MODEL,
            "你是一个专业的学术论文方法分析助手。",
        ),
        "pros_cons": (
            PROS_CONS_PROMPT(truncated),
            PRO_MODEL,
            "你是一个专业的学术论文审稿专家。",
        ),
        "terms": (
            TERMS_PROMPT(truncated),
            FLASH_MODEL,
            "你是一个专业的学术论文术语提取助手。",
        ),
    }

    # ---- Step 3: 并行执行分析任务 ----
    with ThreadPoolExecutor(max_workers=5) as executor:
        future_map: dict[Any, str] = {}
        for key, (task_prompt, task_model, task_system) in tasks.items():
            future = executor.submit(
                call_deepseek,
                prompt=task_prompt,
                model=task_model,
                system_prompt=task_system,
            )
            future_map[future] = key

        for future in as_completed(future_map):
            key = future_map[future]
            try:
                result[key] = future.result()
                logger.info("分析任务 [%s] 完成", key)
            except Exception as e:
                logger.error("分析任务 [%s] 失败: %s", key, e)
                result[key] = f"[分析失败] {e}"
                result["errors"].append(f"{key} 分析失败: {e}")

    logger.info("论文【%s】分析完成", title)
    return result


# ============================================================================
# 追问模式
# ============================================================================

def ask_question(paper_text: str, question: str) -> str:
    """基于论文内容回答用户提出的问题。

    将论文全文作为上下文，结合用户问题构造 Prompt 发送给 DeepSeek。

    Args:
        paper_text: 论文全文文本。
        question: 用户提出的问题。

    Returns:
        DeepSeek 基于论文内容生成的回答。

    Raises:
        DeepSeekAPIError: API 调用失败。
    """
    truncated: str = _truncate_text(paper_text, MAX_PAPER_CHARS)
    prompt: str = QA_PROMPT(truncated, question)

    logger.info("追问模式：问题长度 %d 字符", len(question))
    return call_deepseek(
        prompt=prompt,
        model=FLASH_MODEL,
        system_prompt="你是一个专业的学术论文问答助手，请基于论文内容严谨回答。",
    )


# ============================================================================
# 内部工具函数
# ============================================================================

def _truncate_text(text: str, max_chars: int) -> str:
    """将文本截断到指定最大字符数。

    优先保留文本前部（通常包含摘要和引言），
    如果超出限制则在末尾追加截断提示。

    Args:
        text: 原始文本。
        max_chars: 最大字符数限制。

    Returns:
        截断后的文本。
    """
    if len(text) <= max_chars:
        return text
    logger.warning("文本过长 (%d)，截断至 %d 字符", len(text), max_chars)
    return text[:max_chars] + "\n\n[文本过长，后续内容已截断]"


def _parse_json_response(response: str) -> list[dict[str, Any]]:
    """尝试从 API 响应中解析 JSON 数组。

    支持 DeepSeek 返回的 Markdown 代码块包裹格式，
    也支持纯 JSON 字符串。

    Args:
        response: API 返回的原始文本。

    Returns:
        解析后的字典列表，解析失败返回空列表。
    """
    # 尝试从 Markdown 代码块中提取
    code_block_match = __import__("re").search(
        r"```(?:json)?\s*([\s\S]*?)```", response
    )
    if code_block_match:
        json_str: str = code_block_match.group(1).strip()
    else:
        json_str = response.strip()

    try:
        parsed: Any = json.loads(json_str)
        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict) and "sections" in parsed:
            return parsed["sections"]
        logger.warning("JSON 格式不符合预期（期望数组），收到: %s", type(parsed))
        return []
    except json.JSONDecodeError as e:
        logger.warning("JSON 解析失败: %s，原始响应前200字符: %s", e, response[:200])
        return []

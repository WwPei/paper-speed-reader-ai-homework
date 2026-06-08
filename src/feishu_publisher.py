"""
飞书发布模块 - Demo 版本

提供两种发布策略：
    策略一（优先）：通过飞书开放平台 REST API 创建在线文档
    策略二（备选）：本地保存 Markdown 文件为 `.md`

统一入口：publish_report(report_md, title) -> str
"""

import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Optional

import requests

from src.config import FEISHU_APP_ID, FEISHU_APP_SECRET

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 飞书 API 常量
# ---------------------------------------------------------------------------

FEISHU_AUTH_URL = (
    "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
)
FEISHU_CREATE_DOC_URL = "https://open.feishu.cn/open-apis/docx/v1/documents"
FEISHU_DOC_BLOCKS_URL = (
    "https://open.feishu.cn/open-apis/docx/v1/documents"
    "/{document_id}/blocks/{document_id}/children"
)

# 飞书 Docx Block 类型常量
BLOCK_TYPE_TEXT = 2       # 普通文本
BLOCK_TYPE_H1 = 3         # 一级标题
BLOCK_TYPE_H2 = 4         # 二级标题
BLOCK_TYPE_H3 = 5         # 三级标题
BLOCK_TYPE_H4 = 6         # 四级标题
BLOCK_TYPE_H5 = 7         # 五级标题
BLOCK_TYPE_H6 = 8         # 六级标题
BLOCK_TYPE_BULLET = 12    # 无序列表
BLOCK_TYPE_ORDERED = 13   # 有序列表
BLOCK_TYPE_CODE = 14      # 代码块
BLOCK_TYPE_QUOTE = 15     # 引用块
BLOCK_TYPE_DIVIDER = 22   # 分割线

# 支持的最大标题级别
MAX_HEADING_LEVEL = 6

# 本地报告输出目录
_LOCAL_REPORT_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "output"
)


# ===================================================================
# 飞书消息发送（供 Bot 模块复用）
# ===================================================================

def send_feishu_message(chat_id: str, text: str) -> bool:
    """以机器人身份发送文本消息到指定 chat_id。

    供 bot_processor 等模块复用，避免各处重复实现飞书消息发送逻辑。

    Args:
        chat_id: 飞书会话 ID（群聊或单聊）。
        text: 纯文本消息内容。

    Returns:
        发送成功返回 True，失败返回 False。
    """
    try:
        token = get_tenant_access_token()
        content = json.dumps({"text": text}, ensure_ascii=False)
        resp = requests.post(
            "https://open.feishu.cn/open-apis/im/v1/messages",
            params={"receive_id_type": "chat_id"},
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json={
                "receive_id": chat_id,
                "msg_type": "text",
                "content": content,
            },
            timeout=15,
        )
        data = resp.json()
        if data.get("code") != 0:
            logger.error("发送消息失败: %s", data.get("msg"))
            return False
        return True
    except Exception as exc:
        logger.error("发送消息异常: %s", exc)
        return False


# ===================================================================
# 策略一：飞书 REST API
# ===================================================================

def get_tenant_access_token() -> str:
    """获取飞书 tenant_access_token。

    使用 APP_ID 与 APP_SECRET 向飞书开放平台换取 tenant_access_token，
    有效期为 2 小时。

    Returns:
        str: tenant_access_token 字符串

    Raises:
        ValueError: FEISHU_APP_ID 或 FEISHU_APP_SECRET 未配置（为空字符串）
        requests.Timeout: 网络请求超时
        ConnectionError: 无法连接飞书服务器
        RuntimeError: 飞书 API 返回非 0 错误码
    """
    if not FEISHU_APP_ID or not FEISHU_APP_SECRET:
        raise ValueError("FEISHU_APP_ID 或 FEISHU_APP_SECRET 未配置，无法获取 token")

    payload: dict[str, str] = {
        "app_id": FEISHU_APP_ID,
        "app_secret": FEISHU_APP_SECRET,
    }

    try:
        resp = requests.post(
            FEISHU_AUTH_URL,
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
    except requests.Timeout:
        raise requests.Timeout("获取 tenant_access_token 超时")
    except requests.ConnectionError as exc:
        raise ConnectionError(f"无法连接飞书服务器: {exc}") from exc

    data: dict[str, Any] = resp.json()
    code: int = data.get("code", -1)

    if code != 0:
        msg: str = data.get("msg", "未知错误")
        raise RuntimeError(
            f"获取 tenant_access_token 失败: code={code}, msg={msg}"
        )

    token: str = data.get("tenant_access_token", "")
    if not token:
        raise RuntimeError("获取 tenant_access_token 成功但返回值为空")

    logger.info("成功获取 tenant_access_token")
    return token


# ---------------------------------------------------------------------------
# Markdown -> 飞书 Block 转换
# ---------------------------------------------------------------------------

# 标题匹配：行首 1~6 个 # + 空格
_HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)

# 无序列表项匹配：- 或 * + 空格
_BULLET_PATTERN = re.compile(r"^[-*]\s+(.+)$")

# 有序列表项匹配：数字. + 空格
_ORDERED_PATTERN = re.compile(r"^\d+\.\s+(.+)$")

# 分割线匹配
_DIVIDER_PATTERN = re.compile(r"^[-*_]{3,}\s*$")

# 行内粗体 **text**
_BOLD_PATTERN = re.compile(r"\*\*(.+?)\*\*")

# 行内斜体 *text*（不匹配 **）
_ITALIC_PATTERN = re.compile(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)")


def _parse_inline_styles(text: str) -> list[dict[str, Any]]:
    """解析行内 Markdown 样式（粗体、斜体），转换为飞书 text_element 列表。

    Args:
        text: 单行文本

    Returns:
        list[dict]: 飞书 text_element 列表
    """
    if not text:
        return [{"text_run": {"content": ""}}]

    # 合并粗体和斜体标记，统一扫描
    combined_pattern = re.compile(
        r"(\*\*(.+?)\*\*)|((?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*))"
    )

    elements: list[dict[str, Any]] = []
    cursor = 0

    for match in combined_pattern.finditer(text):
        start, end = match.span()

        # 匹配前的纯文本
        if start > cursor:
            elements.append({
                "text_run": {"content": text[cursor:start]}
            })

        if match.group(2) is not None:
            # 粗体 **...**
            elements.append({
                "text_run": {
                    "content": match.group(2),
                    "text_element_style": {"bold": True},
                }
            })
        elif match.group(4) is not None:
            # 斜体 *...*
            elements.append({
                "text_run": {
                    "content": match.group(4),
                    "text_element_style": {"italic": True},
                }
            })

        cursor = end

    # 剩余纯文本
    if cursor < len(text):
        elements.append({
            "text_run": {"content": text[cursor:]}
        })

    if not elements:
        elements.append({"text_run": {"content": text}})

    return elements


def _make_text_block(text: str) -> dict[str, Any]:
    """构造飞书普通文本 Block。"""
    return {
        "block_type": BLOCK_TYPE_TEXT,
        "text": {
            "elements": _parse_inline_styles(text),
            "style": {},
        },
    }


def _make_heading_block(level: int, text: str) -> dict[str, Any]:
    """构造飞书标题 Block。

    Args:
        level: 标题级别 1~6
        text: 标题文本
    """
    block_type = BLOCK_TYPE_H1 + (level - 1)  # h1=3, h2=4, ...
    heading_key = f"heading{level}"
    return {
        "block_type": block_type,
        heading_key: {
            "elements": [
                {"text_run": {"content": text}}
            ],
            "style": {},
        },
    }


def _make_bullet_block(text: str) -> dict[str, Any]:
    """构造飞书无序列表 Block。"""
    return {
        "block_type": BLOCK_TYPE_BULLET,
        "bullet": {
            "elements": _parse_inline_styles(text),
            "style": {},
        },
    }


def _make_ordered_block(text: str) -> dict[str, Any]:
    """构造飞书有序列表 Block。"""
    return {
        "block_type": BLOCK_TYPE_ORDERED,
        "ordered": {
            "elements": _parse_inline_styles(text),
            "style": {},
        },
    }


def _make_divider_block() -> dict[str, Any]:
    """构造飞书分割线 Block。"""
    return {"block_type": BLOCK_TYPE_DIVIDER, "divider": {}}


def _convert_markdown_to_blocks(markdown_content: str) -> list[dict[str, Any]]:
    """将 Markdown 文本转换为飞书文档 Block 列表（简化版）。

    支持的 Markdown 语法：
        - # ~ ###### 标题
        - - 或 * 开头的无序列表
        - 数字. 开头的有序列表
        - --- / *** / ___ 分割线
        - 普通段落
        - 行内 **粗体** 和 *斜体*

    Args:
        markdown_content: Markdown 格式文本

    Returns:
        list[dict]: 飞书 Block 对象列表，可直接提交到 blocks API
    """
    blocks: list[dict[str, Any]] = []

    lines = markdown_content.split("\n")
    i = 0

    while i < len(lines):
        line = lines[i].rstrip()

        # 跳过纯空行
        if not line:
            i += 1
            continue

        # --- 分割线 ---
        if _DIVIDER_PATTERN.match(line):
            blocks.append(_make_divider_block())
            i += 1
            continue

        # --- 标题 ---
        heading_match = _HEADING_PATTERN.match(line)
        if heading_match:
            level = min(len(heading_match.group(1)), MAX_HEADING_LEVEL)
            heading_text = heading_match.group(2).strip()
            if heading_text:
                blocks.append(_make_heading_block(level, heading_text))
            i += 1
            continue

        # --- 表格行：跳过（报告中的表格在飞书中展示为段落）---
        if line.startswith("|") and line.endswith("|"):
            # 表格分隔行（|------|------|）直接跳过
            if set(line.strip()) <= {"|", "-", " "}:
                i += 1
                continue
            # 表格数据行转为段落
            clean = "  ".join(
                c.strip() for c in line.split("|") if c.strip()
            )
            if clean:
                blocks.append(_make_text_block(clean))
            i += 1
            continue

        # --- 无序列表 ---
        bullet_match = _BULLET_PATTERN.match(line)
        if bullet_match:
            text = bullet_match.group(1).strip()
            if text:
                blocks.append(_make_bullet_block(text))
            i += 1
            continue

        # --- 有序列表 ---
        ordered_match = _ORDERED_PATTERN.match(line)
        if ordered_match:
            text = ordered_match.group(1).strip()
            if text:
                blocks.append(_make_ordered_block(text))
            i += 1
            continue

        # --- 普通段落：收集连续非空、非特殊行 ---
        para_lines: list[str] = []
        while i < len(lines) and lines[i].strip():
            cur = lines[i].strip()
            if (
                _HEADING_PATTERN.match(cur)
                or _BULLET_PATTERN.match(cur)
                or _ORDERED_PATTERN.match(cur)
                or _DIVIDER_PATTERN.match(cur)
            ):
                break
            if not (cur.startswith("|") and cur.endswith("|")):
                para_lines.append(cur)
            i += 1

        if para_lines:
            para_text = " ".join(para_lines).strip()
            if para_text:
                blocks.append(_make_text_block(para_text))

    return blocks


# ---------------------------------------------------------------------------
# 文档创建
# ---------------------------------------------------------------------------

def create_feishu_doc(title: str, content: str) -> str:
    """创建飞书文档并写入 Markdown 内容。

    流程：
        1. 获取 tenant_access_token
        2. 创建空白文档
        3. 将 Markdown 内容转换为 Block 列表并写入文档

    Args:
        title: 文档标题
        content: Markdown 格式的论文报告内容

    Returns:
        str: 飞书文档访问 URL

    Raises:
        ValueError: 飞书应用凭证未配置
        requests.Timeout: 网络请求超时
        ConnectionError: 无法连接飞书服务器
        RuntimeError: 飞书 API 返回错误
    """
    # 1. 获取鉴权 token
    token = get_tenant_access_token()
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    # 2. 创建空白文档
    try:
        resp = requests.post(
            FEISHU_CREATE_DOC_URL,
            json={"title": title},
            headers=headers,
            timeout=30,
        )
        resp.raise_for_status()
    except requests.Timeout:
        raise requests.Timeout("创建飞书文档超时")
    except requests.ConnectionError as exc:
        raise ConnectionError(f"无法连接飞书服务器: {exc}") from exc

    data: dict[str, Any] = resp.json()
    code: int = data.get("code", -1)
    if code != 0:
        msg: str = data.get("msg", "未知错误")
        raise RuntimeError(f"创建飞书文档失败: code={code}, msg={msg}")

    doc_info: dict[str, Any] = data.get("data", {}).get("document", {})
    document_id: str = doc_info.get("document_id", "")
    doc_url: str = doc_info.get(
        "url", f"https://bytedance.feishu.cn/docx/{document_id}"
    )

    if not document_id:
        raise RuntimeError("创建文档成功但未获取到 document_id")

    logger.info("飞书文档已创建: document_id=%s", document_id)

    # 3. 将 Markdown 转换为 Block 并分批写入文档（每次最多50个）
    blocks = _convert_markdown_to_blocks(content)
    if blocks:
        blocks_url = FEISHU_DOC_BLOCKS_URL.format(document_id=document_id)
        batch_size = 50

        for batch_idx in range(0, len(blocks), batch_size):
            batch = blocks[batch_idx:batch_idx + batch_size]
            try:
                resp = requests.post(
                    blocks_url,
                    json={"children": batch},
                    headers=headers,
                    timeout=60,
                )
                if resp.status_code != 200:
                    error_detail = resp.text[:500]
                    logger.error(
                        "飞书 blocks API 错误 (HTTP %d) 第%d批: %s",
                        resp.status_code,
                        batch_idx // batch_size + 1,
                        error_detail,
                    )
                    raise RuntimeError(
                        f"写入飞书文档失败 (HTTP {resp.status_code}): {error_detail}"
                    )

                data = resp.json()
                code = data.get("code", -1)
                if code != 0:
                    msg = data.get("msg", "未知错误")
                    raise RuntimeError(
                        f"写入飞书文档内容失败: code={code}, msg={msg}"
                    )
            except requests.Timeout:
                raise requests.Timeout("写入飞书文档内容超时")
            except requests.ConnectionError as exc:
                raise ConnectionError(f"无法连接飞书服务器: {exc}") from exc

        logger.info(
            "飞书文档内容写入成功 (%d 个块, %d 批): %s",
            len(blocks),
            (len(blocks) + batch_size - 1) // batch_size,
            doc_url,
        )

    return doc_url


def _set_doc_public(document_id: str, headers: dict) -> None:
    """尝试将文档设置为企业内全员可读。

    如果应用缺少 drive:permission 权限，跳过并提示用户手动授权。

    Args:
        document_id: 飞书文档 ID。
        headers: 含 Authorization 的请求头。
    """
    try:
        resp = requests.patch(
            f"https://open.feishu.cn/open-apis/drive/v1/permissions"
            f"/{document_id}/public?type=docx",
            headers=headers,
            json={
                "link_share_entity": "tenant_readable",
                "external_access_entity": "open",
            },
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            if data.get("code") == 0:
                logger.info("文档权限已设置为企业内可读")
            else:
                logger.warning("文档权限设置失败: code=%s msg=%s",
                               data.get("code"), data.get("msg"))
        elif resp.status_code == 403:
            logger.warning(
                "文档权限设置被拒（应用缺少 drive:permission 权限），"
                "文档仅机器人可访问。请在飞书开放平台添加此权限后重试。"
            )
    except Exception as exc:
        logger.warning("文档权限设置异常: %s", exc)


# ===================================================================
# 策略二：本地保存
# ===================================================================

def save_report_locally(
    report_md: str,
    filename: Optional[str] = None,
) -> str:
    """将报告以 Markdown 文件形式保存到本地。

    默认保存到项目 output/ 目录下。若未提供文件名，则自动以
    ``论文速读报告_YYYYmmdd_HHMMSS.md`` 格式命名。

    Args:
        report_md: Markdown 格式的报告内容
        filename: 文件名（不含路径），若为 None 则自动生成

    Returns:
        str: 保存的文件绝对路径

    Raises:
        OSError: 目录创建或文件写入失败
    """
    # 确保输出目录存在
    try:
        os.makedirs(_LOCAL_REPORT_DIR, exist_ok=True)
    except OSError as exc:
        raise OSError(f"创建输出目录失败: {_LOCAL_REPORT_DIR}") from exc

    # 自动生成文件名
    if filename is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"论文速读报告_{timestamp}.md"

    # 补齐 .md 后缀
    if not filename.endswith(".md"):
        filename += ".md"

    filepath = os.path.join(_LOCAL_REPORT_DIR, filename)

    # 写入文件
    try:
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(report_md)
    except OSError as exc:
        raise OSError(f"写入报告文件失败: {exc}") from exc

    logger.info("报告已保存到本地: %s", filepath)
    return filepath


# ===================================================================
# 统一发布入口
# ===================================================================

def publish_report(report_md: str, title: str) -> str:
    """发布论文报告（统一入口，自动选择策略）。

    发布策略：
        1. **优先** 调用飞书开放平台 API，创建在线飞书文档。
        2. **备选一** 使用 lark-cli 以个人身份创建飞书文档（权限自动正确）。
        3. **降级** 本地保存 Markdown 文件。

    Args:
        report_md: Markdown 格式的报告内容
        title: 报告标题（飞书文档标题）

    Returns:
        str: 飞书文档 URL 或本地文件绝对路径
    """
    # ---- 策略一：飞书 REST API ----
    if FEISHU_APP_ID and FEISHU_APP_SECRET:
        try:
            logger.info("策略一：尝试通过飞书 API 发布报告...")
            doc_url = create_feishu_doc(title, report_md)
            logger.info("飞书文档发布成功: %s", doc_url)
            return doc_url
        except ValueError as exc:
            logger.warning("飞书配置不完整，跳过策略一: %s", exc)
        except requests.Timeout as exc:
            logger.warning("飞书 API 超时，跳过策略一: %s", exc)
        except ConnectionError as exc:
            logger.warning("飞书网络连接失败，跳过策略一: %s", exc)
        except RuntimeError as exc:
            logger.warning("飞书 API 调用失败，跳过策略一: %s", exc)
        except Exception as exc:
            logger.warning(
                "飞书发布出现未预期错误，跳过策略一: %s", exc, exc_info=True
            )
    else:
        logger.info("飞书未配置（APP_ID 或 APP_SECRET 为空），跳过策略一")

    # ---- 策略二：lark-cli（个人身份创建文档，无权限问题） ----
    doc_url = _publish_via_larkcli(report_md, title)
    if doc_url:
        return doc_url

    # ---- 策略三：本地保存 ----
    logger.info("策略三：降级为本地保存...")
    filepath = save_report_locally(report_md)
    logger.info("报告已保存到本地: %s", filepath)
    return filepath


def _publish_via_larkcli(report_md: str, title: str) -> str:
    """通过 lark-cli 以当前用户身份创建飞书文档。

    文档属于登录的飞书用户，无需额外配置权限即可访问。

    Args:
        report_md: Markdown 格式的报告内容。
        title: 文档标题。

    Returns:
        飞书文档 URL，失败返回空字符串。
    """
    import subprocess
    import tempfile

    try:
        # 将报告写入临时文件
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".md", encoding="utf-8", delete=False
        ) as tmp:
            tmp.write(report_md)
            tmp_path = tmp.name

        # 调用 lark-cli 创建文档
        result = subprocess.run(
            [
                "lark-cli", "docs", "create",
                "--title", f"论文速读: {title}",
                "--content", tmp_path,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )

        # 清理临时文件
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

        if result.returncode != 0:
            logger.warning("lark-cli 失败: %s", result.stderr.strip()[:200])
            return ""

        # 从输出中提取文档 URL
        output = result.stdout + result.stderr
        import re as _re
        url_match = _re.search(
            r"https?://[^\s]*feishu\.cn/[^\s]+", output
        )
        if url_match:
            url = url_match.group(0).rstrip(".")
            logger.info("lark-cli 文档创建成功: %s", url)
            return url

        logger.warning("lark-cli 成功但未找到文档 URL")
        return ""
    except FileNotFoundError:
        logger.info("lark-cli 未安装，跳过策略二")
        return ""
    except Exception as exc:
        logger.warning("lark-cli 执行异常: %s", exc)
        return ""

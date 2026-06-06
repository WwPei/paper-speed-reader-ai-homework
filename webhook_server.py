# -*- coding: utf-8 -*-
"""
飞书机器人 Webhook 服务 — 替代 Coze 工作流

功能：
    - 接收飞书机器人消息回调（文本/文件）
    - 调用本地 CLI 分析链路：提取 → 分析 → 报告 → 飞书文档
    - 异步回复机器人消息

用法：
    python webhook_server.py                    # 默认 5000 端口
    python webhook_server.py --port 8080        # 指定端口

搭配 ngrok 暴露公网：
    ngrok http 5000
    → 飞书开放平台「机器人」→「消息卡片请求网址」填 ngrok URL + /feishu/callback
"""

import argparse
import hashlib
import json
import logging
import os
import sys
import time
import traceback
from base64 import b64decode
from datetime import datetime
from threading import Thread
from typing import Any, Optional

import requests
from flask import Flask, request, jsonify, g

# 临时禁止 Flask 的日志输出
import flask.cli

flask.cli.show_server_banner = lambda *a, **k: None

sys.path.insert(0, os.path.dirname(__file__))

from src.config import (
    FEISHU_APP_ID,
    FEISHU_APP_SECRET,
    FEISHU_VERIFICATION_TOKEN,
    FEISHU_ENCRYPT_KEY,
)
from src.paper_analyzer import analyze_paper
from src.report_builder import build_report
from src.feishu_publisher import (
    get_tenant_access_token,
    create_feishu_doc,
    save_report_locally,
    publish_report,
)

# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("webhook")

# ---------------------------------------------------------------------------
# Flask 应用
# ---------------------------------------------------------------------------
app = Flask(__name__)


# ===================================================================
# 飞书事件安全层：签名验证 + AES 解密
# ===================================================================

# 检查是否在飞书后台开启了加密模式
_ENCRYPT_ENABLED = bool(FEISHU_ENCRYPT_KEY)
# 检查是否配置了签名验证 Token
_SIGN_ENABLED = bool(FEISHU_VERIFICATION_TOKEN) or _ENCRYPT_ENABLED

# 验证模式标签（用于启动日志）
_SECURITY_MODE = "加密+签名" if _ENCRYPT_ENABLED else (
    "仅签名" if _SIGN_ENABLED else "未启用（不安全）"
)


def _verify_signature(timestamp: str, nonce: str, signature: str) -> bool:
    """验证飞书请求签名。

    飞书签名算法：SHA256(timestamp + nonce + verification_token)

    Args:
        timestamp: X-Lark-Request-Timestamp 请求头。
        nonce: X-Lark-Request-Nonce 请求头。
        signature: X-Lark-Signature 请求头。

    Returns:
        签名匹配返回 True，否则返回 False。
    """
    token = FEISHU_VERIFICATION_TOKEN or FEISHU_ENCRYPT_KEY
    if not token:
        return True  # 未配置则跳过

    raw = f"{timestamp}{nonce}{token}"
    expected = hashlib.sha256(raw.encode("utf-8")).hexdigest().lower()
    actual = signature.lower()
    if expected != actual:
        logger.warning(
            "签名验证失败: expected=%s... actual=%s...",
            expected[:8],
            actual[:8],
        )
    return expected == actual


def _decrypt_body(encrypted: str) -> dict:
    """使用 AES-256-CBC 解密飞书加密请求体。

    飞书加密算法：
        - Key: Encrypt Key（Base64 解码后的 32 字节）
        - IV: Key 的前 16 字节
        - 密文: Base64 编码的 AES-CBC 密文
        - Padding: PKCS7

    Args:
        encrypted: Base64 编码的密文字符串。

    Returns:
        解密后的 JSON 字典。

    Raises:
        ValueError: 解密失败。
    """
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.backends import default_backend
    except ImportError:
        raise ImportError(
            "飞书加密模式需要 cryptography 库，请运行: pip install cryptography"
        )

    # 解码 Encrypt Key（Base64 → 32 字节 AES-256 密钥）
    key = b64decode(FEISHU_ENCRYPT_KEY)
    if len(key) != 32:
        raise ValueError(
            f"Encrypt Key 长度错误: 期望 32 字节，实际 {len(key)} 字节。"
            f"请检查 .env 中 FEISHU_ENCRYPT_KEY 是否完整复制。"
        )

    # IV 取密钥前 16 字节（飞书约定）
    iv = key[:16]
    ciphertext = b64decode(encrypted)

    # AES-256-CBC 解密
    cipher = Cipher(
        algorithms.AES(key),
        modes.CBC(iv),
        backend=default_backend(),
    )
    decryptor = cipher.decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()

    # 去除 PKCS7 填充
    unpadder = padding.PKCS7(128).unpadder()
    plaintext = unpadder.update(padded) + unpadder.finalize()

    return json.loads(plaintext.decode("utf-8"))


@app.before_request
def _feishu_security_check():
    """对所有 /feishu/callback 请求执行安全校验。

    执行顺序：
        1. 检查是否加密 → 解密请求体
        2. 检查是否签名 → 验证签名头
        3. 将验证后的 JSON 存入 flask.g.validated_body
    """
    if request.path != "/feishu/callback":
        return

    # ---- 读取原始请求体 ----
    raw_body = request.get_data(as_text=True)

    # ---- 确定用于签名验证的 body 字符串 ----
    body_for_sign = raw_body

    # ---- 解密（如果开启） ----
    if _ENCRYPT_ENABLED:
        try:
            encrypted_wrapper = json.loads(raw_body)
            encrypted_text = encrypted_wrapper.get("encrypt", "")
            if encrypted_text:
                flask.g.validated_body = _decrypt_body(encrypted_text)
                body_for_sign = encrypted_text  # 加密模式用密文计算签名
            else:
                # URL 验证请求是明文的，不需要解密
                flask.g.validated_body = encrypted_wrapper
        except Exception as exc:
            logger.error("请求解密失败: %s", exc)
            return jsonify({"code": -1, "msg": "decrypt failed"}), 403
    else:
        # 明文模式：直接解析 JSON
        try:
            flask.g.validated_body = json.loads(raw_body)
        except json.JSONDecodeError:
            logger.warning("请求体非 JSON")
            return jsonify({"code": -1, "msg": "invalid json"}), 400

    # ---- URL 验证请求不需要签名校验 ----
    if flask.g.validated_body.get("type") == "url_verification":
        return  # 直接放行，飞书 URL 验证不带签名头

    # ---- 签名验证（如果开启） ----
    if _SIGN_ENABLED:
        timestamp = request.headers.get("X-Lark-Request-Timestamp", "")
        nonce = request.headers.get("X-Lark-Request-Nonce", "")
        signature = request.headers.get("X-Lark-Signature", "")

        if not timestamp or not nonce or not signature:
            logger.warning("缺少签名头: ts=%s nonce=%s sig=%s",
                           bool(timestamp), bool(nonce), bool(signature))
            return jsonify({"code": -1, "msg": "missing signature headers"}), 403

        if not _verify_signature(timestamp, nonce, signature):
            return jsonify({"code": -1, "msg": "invalid signature"}), 403


# ===================================================================
# 飞书消息发送
# ===================================================================

def _reply_text(chat_id: str, text: str) -> bool:
    """以机器人身份发送文本消息到指定 chat_id。

    Args:
        chat_id: 飞书会话 ID（群聊或单聊）。
        text: 纯文本消息内容。

    Returns:
        发送成功返回 True，失败返回 False。
    """
    try:
        token = get_tenant_access_token()
        # 飞书消息 content 需要是 JSON 字符串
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
# 论文分析（后台线程）
# ===================================================================

def _process_paper_async(chat_id: str, paper_text: str, title: str = ""):
    """在后台线程中执行论文分析全流程，完成后回复用户。

    Args:
        chat_id: 飞书会话 ID。
        paper_text: 论文纯文本内容。
        title: 论文标题（可选）。
    """
    t_start = time.time()
    logger.info("[%s] 开始分析，文本长度 %d", chat_id, len(paper_text))

    try:
        # ---- 步骤 1: 分析 ----
        result = analyze_paper(paper_text, title=title or "未知论文")

        # ---- 步骤 2: 组装报告 ----
        actual_title = result.get("title", title or "未知论文")
        report_md = build_report(
            title=actual_title,
            author="",
            year="",
            venue="",
            summary=result.get("summary", ""),
            contrib=result.get("contrib", ""),
            method=result.get("method", ""),
            pros_cons=result.get("pros_cons", ""),
            terms=result.get("terms", ""),
        )

        # ---- 步骤 3: 发布 ----
        doc_url = publish_report(report_md, f"论文速读: {actual_title}")

        # ---- 步骤 4: 回复用户 ----
        errors = result.get("errors", [])
        elapsed = time.time() - t_start

        summary_preview = result.get("summary", "")[:150]
        if summary_preview:
            summary_preview += "..."

        msg_lines = [
            f"[OK] 解析完成！(耗时 {elapsed:.0f}s)",
            f"",
            f"论文: {actual_title}",
        ]
        if summary_preview:
            msg_lines.append(f"摘要: {summary_preview}")

        if doc_url.startswith("http"):
            msg_lines.append(f"完整报告: {doc_url}")

        if errors:
            msg_lines.append(f"")
            msg_lines.append(f"注意: {len(errors)} 项分析任务未完成")

        _reply_text(chat_id, "\n".join(msg_lines))
        logger.info("[%s] 完成，耗时 %.1fs", chat_id, elapsed)

    except Exception as exc:
        elapsed = time.time() - t_start
        logger.error("[%s] 分析失败 (%0.1fs): %s", chat_id, elapsed, exc)
        traceback.print_exc()
        _reply_text(
            chat_id,
            f"分析失败 ({elapsed:.0f}s): {exc}\n"
            f"请检查论文文本是否完整，或稍后重试。",
        )


# ===================================================================
# Webhook 路由
# ===================================================================

@app.route("/feishu/callback", methods=["POST"])
def feishu_callback():
    """飞书开放平台事件回调入口。

    处理两种事件：
        1. url_verification  — 飞书首次配置时的 URL 验证
        2. im.message.receive_v1 — 机器人收到消息

    请求体已由 @app.before_request 安全校验层完成解密和签名验证，
    存储于 flask.g.validated_body。
    """
    body = g.validated_body

    event_type = body.get("type", "")

    # ---- URL 验证 ----
    if event_type == "url_verification":
        challenge = body.get("challenge", "")
        logger.info("URL 验证请求, challenge=%s", challenge[:20])
        return jsonify({"challenge": challenge})

    # ---- 消息事件 ----
    header = body.get("header", {})
    event_type_header = header.get("event_type", "")

    if event_type_header != "im.message.receive_v1":
        # 非消息事件，返回成功避免飞书重试
        return jsonify({"code": 0})

    event = body.get("event", {})
    message = event.get("message", {})
    msg_type = message.get("message_type", "")
    chat_id = message.get("chat_id", "")
    msg_id = message.get("message_id", "")

    logger.info("收到消息 [%s] type=%s chat=%s", msg_id, msg_type, chat_id[:20])

    # ---- 文本消息 ----
    if msg_type == "text":
        content = json.loads(message.get("content", "{}"))
        text = content.get("text", "").strip()
        # 去除 @ 提及
        text = text.replace("@_all", "").replace("@_user_1", "").strip()

        if not text:
            _reply_text(chat_id, "请发送论文文本，我来帮你速读。\n"
                          "支持：\n  - 直接粘贴论文文本\n  - 上传 PDF 文件")
            return jsonify({"code": 0})

        # 检查是否只是闲聊（非论文内容）
        if len(text) < 200:
            quick_check = _is_greeting_or_short(text)
            if quick_check:
                _reply_text(chat_id, quick_check)
                return jsonify({"code": 0})

        # 先回复确认
        _reply_text(chat_id, "收到论文文本，正在分析中... (预计 30-60 秒)")

        # 后台执行分析
        Thread(
            target=_process_paper_async,
            args=(chat_id, text),
            daemon=True,
        ).start()

        return jsonify({"code": 0})

    # ---- 文件消息（PDF）----
    if msg_type == "file":
        file_key = message.get("file_key", "")
        file_name = message.get("file_name", "未知论文")

        if file_key:
            _reply_text(chat_id, f"收到文件 {file_name}，正在下载解析...")
            Thread(
                target=_process_file_async,
                args=(chat_id, file_key, file_name),
                daemon=True,
            ).start()
        else:
            _reply_text(chat_id, "无法读取文件，请重新上传或直接粘贴论文文本。")

        return jsonify({"code": 0})

    # ---- 不支持的消息类型 ----
    _reply_text(chat_id, "请直接发送论文文本，或上传 PDF 文件。")
    return jsonify({"code": 0})


# ===================================================================
# 文件处理
# ===================================================================

def _process_file_async(chat_id: str, file_key: str, file_name: str):
    """后台处理飞书文件：下载 → 提取文本 → 分析 → 回复。

    Args:
        chat_id: 飞书会话 ID。
        file_key: 飞书文件标识。
        file_name: 原始文件名。
    """
    try:
        # ---- 下载文件 ----
        token = get_tenant_access_token()
        resp = requests.get(
            f"https://open.feishu.cn/open-apis/drive/v1/medias/{file_key}/download",
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        if resp.status_code != 200:
            _reply_text(chat_id, f"文件下载失败 (HTTP {resp.status_code})")
            return

        # 保存临时文件
        tmp_path = os.path.join(
            os.path.dirname(__file__), "output", f"_tmp_{chat_id[:8]}.pdf"
        )
        os.makedirs(os.path.dirname(tmp_path), exist_ok=True)
        with open(tmp_path, "wb") as f:
            f.write(resp.content)

        # ---- 提取文本 ----
        from src.pdf_extractor import extract_pdf_text, clean_text

        try:
            raw = extract_pdf_text(tmp_path)
            text = clean_text(raw)
        except Exception as exc:
            _reply_text(chat_id, f"PDF 解析失败: {exc}\n请直接粘贴论文文本。")
            return
        finally:
            # 清理临时文件
            try:
                os.remove(tmp_path)
            except OSError:
                pass

        if not text or len(text) < 100:
            _reply_text(chat_id, "PDF 中未提取到有效文本。可能是扫描版 PDF，请直接粘贴文本。")
            return

        _reply_text(chat_id, f"文本提取完成 ({len(text)} 字符)，正在分析...")

        # ---- 分析 ----
        _process_paper_async(
            chat_id, text, title=file_name.replace(".pdf", "")
        )

    except Exception as exc:
        logger.error("文件处理异常: %s", exc)
        traceback.print_exc()
        _reply_text(chat_id, f"文件处理失败: {exc}")


# ===================================================================
# 辅助函数
# ===================================================================

def _is_greeting_or_short(text: str) -> Optional[str]:
    """判断短文本是否为非论文内容，返回友好回复。

    Args:
        text: 用户文本。

    Returns:
        如果是问候/短句，返回回复文本；否则返回 None（表示可能是论文内容）。
    """
    greetings = {"你好", "hello", "hi", "在吗", "帮助", "help", "怎么用", "使用说明"}
    text_lower = text.lower().strip().rstrip("?？!！")

    if text_lower in greetings or len(text) < 30:
        return (
            "[BEAT] 论文速读器\n"
            "---\n"
            "**使用方法：**\n"
            "1. 直接发送论文文本，我帮你分析\n"
            "2. 上传 PDF 文件\n"
            "3. 发送「帮助」查看此信息\n"
            "---\n"
            "支持的分析内容：中文摘要、核心贡献、方法框架、优缺点、术语解释\n"
            "报告会自动生成飞书文档。"
        )
    return None


# ===================================================================
# 健康检查 + 启动
# ===================================================================

@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "ok",
        "time": datetime.now().isoformat(),
        "feishu_configured": bool(FEISHU_APP_ID and FEISHU_APP_SECRET),
    })


def main():
    parser = argparse.ArgumentParser(description="论文速读器 Webhook 服务")
    parser.add_argument("--port", "-p", type=int, default=5000, help="监听端口")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="监听地址")
    args = parser.parse_args()

    # 禁用 Flask 的访问日志（减少噪音）
    log = logging.getLogger("werkzeug")
    log.setLevel(logging.WARNING)

    print("=" * 50)
    print("  论文速读器 Webhook 服务")
    print(f"  地址: http://{args.host}:{args.port}")
    print(f"  回调: http://<你的域名>:{args.port}/feishu/callback")
    print(f"  健康检查: http://{args.host}:{args.port}/health")
    print(f"  飞书配置: {'已配置' if FEISHU_APP_ID else '未配置'}")
    print(f"  安全模式: {_SECURITY_MODE}")
    print("=" * 50)

    if not FEISHU_APP_ID:
        print("[WARN] 飞书未配置，无法发送消息和创建文档")
        print("  请在 .env 中设置 FEISHU_APP_ID 和 FEISHU_APP_SECRET")

    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()

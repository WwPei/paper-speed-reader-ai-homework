# -*- coding: utf-8 -*-
"""
飞书机器人长连接消息处理器

由 Python 启动 lark-cli 子进程（WebSocket 长连接），实时接收消息事件，
调用论文分析链路并回复用户。

启动方式：
    python bot_processor.py

退出方式：
    按 Ctrl+C 优雅关闭
"""

import json
import logging
import os
import signal
import subprocess
import sys
import time
import traceback
from datetime import datetime
from threading import Thread

import requests

sys.path.insert(0, os.path.dirname(__file__))

from src.feishu_publisher import get_tenant_access_token

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
LARK_CLI = os.environ.get("LARK_CLI_PATH", "lark-cli")
EVENT_KEY = "im.message.receive_v1"

# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("bot")

# 已处理事件 ID 集合，防止飞书重发导致重复处理
_processed_events: set = set()


# ===================================================================
# 消息发送
# ===================================================================

def reply_text(chat_id: str, text: str) -> bool:
    """以机器人身份发送文本消息到指定 chat_id。"""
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
# 论文分析（后台线程）
# ===================================================================

def process_paper_async(chat_id: str, paper_text: str, title: str = ""):
    """后台执行论文分析全流程，完成后回复用户。"""
    from src.paper_analyzer import analyze_paper
    from src.report_builder import build_report
    from src.feishu_publisher import publish_report

    t_start = time.time()
    logger.info("[%s] 开始分析，文本长度 %d", chat_id[:20], len(paper_text))

    try:
        result = analyze_paper(paper_text, title=title or "未知论文")
        actual_title = result.get("title", title or "未知论文")
        report_md = build_report(
            title=actual_title,
            author="", year="", venue="",
            summary=result.get("summary", ""),
            contrib=result.get("contrib", ""),
            method=result.get("method", ""),
            pros_cons=result.get("pros_cons", ""),
            terms=result.get("terms", ""),
        )

        errors = result.get("errors", [])
        elapsed = time.time() - t_start

        summary_preview = result.get("summary", "")[:150]
        if summary_preview:
            summary_preview += "..."

        # 先回复用户摘要（不等待文档发布，避免阻塞）
        msg_lines = [
            f"✅ 解析完成！(耗时 {elapsed:.0f}s)",
            f"",
            f"📄 论文: {actual_title}",
        ]
        if summary_preview:
            msg_lines.append(f"📝 摘要: {summary_preview}")
        msg_lines.append(f"📋 正在创建飞书文档...")
        if errors:
            msg_lines.append(f"⚠️ 注意: {len(errors)} 项分析任务未完成")

        reply_text(chat_id, "\n".join(msg_lines))
        logger.info("[%s] 已回复摘要，开始发布文档...", chat_id[:20])

        # 后台发布文档，完成后追加回复
        def publish_and_notify():
            try:
                doc_url = publish_report(report_md, f"论文速读: {actual_title}")
                if doc_url.startswith("http"):
                    reply_text(chat_id, f"📋 完整报告已生成: {doc_url}")
                else:
                    reply_text(chat_id, f"📁 报告已保存到本地: {doc_url}")
                logger.info("[%s] 完成", chat_id[:20])
            except Exception as pub_err:
                logger.error("[%s] 文档发布异常: %s", chat_id[:20], pub_err)

        Thread(target=publish_and_notify, daemon=True).start()

    except Exception as exc:
        elapsed = time.time() - t_start
        logger.error("[%s] 分析失败 (%.1fs): %s", chat_id[:20], elapsed, exc)
        traceback.print_exc()
        reply_text(chat_id, f"❌ 分析失败 ({elapsed:.0f}s): {exc}\n请检查论文文本是否完整，或稍后重试。")


# ===================================================================
# 文件处理
# ===================================================================

def process_file_async(chat_id: str, message_id: str):
    """后台下载飞书文件 → 提取文本 → 分析 → 回复。"""
    from src.pdf_extractor import extract_pdf_text, clean_text

    try:
        token = get_tenant_access_token()

        # Step 1: 拉取消息原始内容，获取 file_key
        msg_resp = requests.get(
            f"https://open.feishu.cn/open-apis/im/v1/messages/{message_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        if msg_resp.status_code != 200:
            reply_text(chat_id, f"❌ 获取消息失败 (HTTP {msg_resp.status_code})")
            return

        msg_data = msg_resp.json()
        if msg_data.get("code") != 0:
            reply_text(chat_id, f"❌ 获取消息失败: {msg_data.get('msg')}")
            return

        items = msg_data.get("data", {}).get("items", [])
        if not items:
            reply_text(chat_id, "❌ 消息内容为空")
            return

        raw_content = items[0].get("body", {}).get("content", "")
        try:
            content_json = json.loads(raw_content)
            file_key = content_json.get("file_key", "")
        except json.JSONDecodeError:
            reply_text(chat_id, "❌ 无法解析文件信息")
            return

        if not file_key:
            reply_text(chat_id, "❌ 未找到文件标识")
            return

        # Step 2: 下载文件
        resp = requests.get(
            f"https://open.feishu.cn/open-apis/im/v1/messages/{message_id}/resources/{file_key}",
            headers={"Authorization": f"Bearer {token}"},
            params={"type": "file"},
            timeout=30,
        )
        if resp.status_code != 200:
            reply_text(chat_id, f"❌ 文件下载失败 (HTTP {resp.status_code})")
            return

        tmp_path = os.path.join(os.path.dirname(__file__), "output", f"_tmp_{chat_id[:8]}.pdf")
        os.makedirs(os.path.dirname(tmp_path), exist_ok=True)
        with open(tmp_path, "wb") as f:
            f.write(resp.content)

        try:
            raw = extract_pdf_text(tmp_path)
            text = clean_text(raw)
        except Exception as exc:
            reply_text(chat_id, f"❌ PDF 解析失败: {exc}\n请直接粘贴论文文本。")
            return
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass

        if not text or len(text) < 100:
            reply_text(chat_id, "❌ PDF 中未提取到有效文本。可能是扫描版 PDF，请直接粘贴文本。")
            return

        reply_text(chat_id, f"📥 文本提取完成 ({len(text)} 字符)，正在分析...")
        process_paper_async(chat_id, text, title="PDF论文")

    except Exception as exc:
        logger.error("文件处理异常: %s", exc)
        traceback.print_exc()
        reply_text(chat_id, f"❌ 文件处理失败: {exc}")


# ===================================================================
# 消息判断
# ===================================================================

def is_greeting_or_short(text: str):
    """判断短文本是否为非论文内容，返回友好回复。"""
    greetings = {"你好", "hello", "hi", "在吗", "帮助", "help", "怎么用", "使用说明"}
    text_lower = text.lower().strip().rstrip("?？!！")

    if text_lower in greetings or len(text) < 30:
        return (
            "🤖 论文速读器\n\n"
            "**使用方法：**\n"
            "1. 直接发送论文文本，我帮你分析\n"
            "2. 上传 PDF 文件\n"
            "3. 发送「帮助」查看此信息\n\n"
            "支持的分析内容：中文摘要、核心贡献、方法框架、优缺点、术语解释\n"
            "报告会自动生成飞书文档。"
        )
    return None


# ===================================================================
# 事件处理
# ===================================================================

def handle_event(event: dict) -> None:
    """处理单条消息事件。"""
    event_id = event.get("event_id", "")
    chat_id = event.get("chat_id", "")
    message_type = event.get("message_type", "")
    message_id = event.get("message_id", "")
    content = event.get("content", "").strip()
    sender_id = event.get("sender_id", "")

    if not chat_id or not message_type:
        return

    # 去重：飞书 WebSocket 可能重发事件（同时检查 event_id 和 message_id）
    if event_id and event_id in _processed_events:
        logger.info("跳过重复事件 [event_id]: %s", event_id)
        return
    if message_id and message_id in _processed_events:
        logger.info("跳过重复事件 [message_id]: %s", message_id)
        return
    if event_id:
        _processed_events.add(event_id)
    if message_id:
        _processed_events.add(message_id)

    logger.info("收到消息 [%s] type=%s sender=%s", message_id, message_type, sender_id[:20])

    # ---- 文本消息 ----
    if message_type == "text":
        text = content.replace("@_all", "").replace("@_user_1", "").strip()

        if not text:
            reply_text(chat_id, "请发送论文文本或上传 PDF 文件，我来帮你速读。")
            return

        quick_reply = is_greeting_or_short(text)
        if quick_reply:
            reply_text(chat_id, quick_reply)
            return

        reply_text(chat_id, "📖 收到论文文本，正在分析中... (预计 30-60 秒)")
        Thread(target=process_paper_async, args=(chat_id, text), daemon=True).start()

    # ---- 文件消息 ----
    elif message_type in ("file", "pdf"):
        reply_text(chat_id, "📥 收到文件，正在下载解析...")
        Thread(target=process_file_async, args=(chat_id, message_id), daemon=True).start()

    else:
        logger.info("不支持的消息类型: %s", message_type)


# ===================================================================
# 主入口
# ===================================================================

def main():
    print("=" * 50)
    print("  论文速读器 - 飞书长连接 Bot")
    print(f"  lark-cli: {LARK_CLI}")
    print(f"  订阅事件: {EVENT_KEY}")
    print(f"  启动时间: {datetime.now().isoformat()}")
    print("=" * 50)
    print()
    print("按 Ctrl+C 安全退出")
    print()

    # 启动 lark-cli 子进程
    # 关键：stdin=PIPE 并保持打开，避免 lark-cli 因 stdin EOF 退出
    proc = subprocess.Popen(
        [LARK_CLI, "event", "consume", EVENT_KEY, "--as", "bot"],
        stdin=subprocess.PIPE,   # 保持管道打开（不写数据、不关闭）
        stdout=subprocess.PIPE,  # 读取 NDJSON 事件流
        stderr=subprocess.PIPE,  # 读取 ready marker 和诊断信息
        text=True,
        encoding="utf-8",
        bufsize=1,               # 行缓冲
    )

    # 后台线程持续读取 stderr
    def _read_stderr():
        for line in proc.stderr:
            line = line.rstrip()
            if line:
                logger.info("[lark-cli] %s", line)

    Thread(target=_read_stderr, daemon=True).start()

    def cleanup():
        """优雅关闭：关闭 lark-cli 的 stdin 触发其退出。"""
        if proc.poll() is None:
            logger.info("正在关闭 lark-cli...")
            try:
                proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                logger.warning("lark-cli 超时未退出，强制终止")
                proc.kill()
                proc.wait()

    # 注册信号处理
    def _on_signal(sig, frame):
        print()
        logger.info("收到退出信号")
        cleanup()
        sys.exit(0)

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    logger.info("等待 lark-cli 建立 WebSocket 长连接...")

    line_count = 0
    try:
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue

            if line_count == 0:
                logger.info("✅ 长连接已建立，开始接收消息")

            try:
                event = json.loads(line)
                handle_event(event)
                line_count += 1
            except json.JSONDecodeError:
                logger.warning("无法解析的 JSON 行: %s", line[:100])
            except Exception as exc:
                logger.error("处理事件异常: %s", exc)
                traceback.print_exc()

    except KeyboardInterrupt:
        pass
    finally:
        cleanup()

    logger.info("Bot 已退出。共处理 %d 条事件", line_count)


if __name__ == "__main__":
    main()

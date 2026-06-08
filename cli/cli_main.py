# -*- coding: utf-8 -*-
"""
论文速读器 - CLI 一站式入口

用法:
    python cli_main.py --pdf paper.pdf
    python cli_main.py --text "论文全文..." --title "论文标题"
    python cli_main.py --pdf paper.pdf --question "这篇论文的方法有什么局限？"
"""

import argparse
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# 修复 Windows 终端 GBK 编码无法输出 emoji 的问题
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from src.pdf_extractor import extract_pdf_text, clean_text
from src.paper_analyzer import analyze_paper, ask_question
from src.report_builder import build_report
from src.feishu_publisher import publish_report, save_report_locally


def run_pipeline(pdf_path: str = None, text: str = None, title: str = None,
                 output: str = None, no_publish: bool = False, no_analysis: bool = False,
                 from_analysis: str = None):
    """执行论文速读完整流程：提取 → 分析 → 报告 → 发布。"""

    # 第一步：获取论文文本
    if pdf_path:
        print(f"[1/5] 正在提取 PDF 文本: {pdf_path}")
        try:
            raw_text = extract_pdf_text(pdf_path)
            text = clean_text(raw_text)
            print(f"      ✓ 提取完成，共 {len(text)} 字符")
        except FileNotFoundError:
            print(f"❌ 文件不存在: {pdf_path}")
            return 1
        except Exception as e:
            print(f"❌ PDF 提取失败: {e}")
            return 1

    if not text and not from_analysis:
        print("❌ 未提供论文文本（--pdf 提取失败或 --text 为空）")
        return 1

    if not title:
        title = "Unknown"

    print(f"      📄 论文: {title}")

    # 第二步：大模型分析（或加载 Claude 分析结果）
    result_dict = None
    if from_analysis:
        print(f"[2/5] 正在加载 Claude Code 分析结果: {from_analysis}")
        try:
            import json as _json
            with open(from_analysis, "r", encoding="utf-8") as f:
                raw = f.read()
            # 修复中文引号被误解析为 JSON 分隔符的问题
            raw = raw.replace("\u201c", "\u300c")  # " → 「
            raw = raw.replace("\u201d", "\u300d")  # " → 」
            result_dict = _json.loads(raw)
            print(f"      ✓ 加载完成，包含 {len(result_dict)} 个分析项")
        except FileNotFoundError:
            print(f"❌ 分析文件不存在: {from_analysis}")
            return 1
        except Exception as e:
            print(f"❌ 加载分析文件失败: {e}")
            return 1
    elif not no_analysis:
        print(f"[2/5] 正在调用 DeepSeek 进行多维度分析...")
        t_start = time.time()
        try:
            result_dict = analyze_paper(text, title)
            elapsed = time.time() - t_start
            print(f"      ✓ 分析完成，耗时 {elapsed:.1f}s")

            if result_dict.get("errors"):
                print(f"      ⚠ 部分任务失败 ({len(result_dict['errors'])} 项):")
                for err in result_dict["errors"]:
                    print(f"        - {err}")
        except Exception as e:
            print(f"❌ 分析失败: {e}")
            return 1
    else:
        print(f"[2/5] 跳过分析（--no-analysis）")
        result_dict = {}

    # 第三步：组装报告
    print(f"[3/5] 正在组装 Markdown 报告...")
    try:
        result_title = result_dict.get("title", title) if result_dict else title
        summary = result_dict.get("summary", "") if result_dict else ""
        contrib = result_dict.get("contrib", "") if result_dict else ""
        method = result_dict.get("method", "") if result_dict else ""
        pros_cons = result_dict.get("pros_cons", "") if result_dict else ""
        terms = result_dict.get("terms", "") if result_dict else ""

        # 解析论文元信息（由 analyze_paper 中 meta 任务提取）
        meta = {}
        meta_raw = result_dict.get("meta", "") if result_dict else ""
        if meta_raw and isinstance(meta_raw, str):
            try:
                import json as _json
                meta = _json.loads(meta_raw)
            except Exception:
                pass

        report_md = build_report(
            title=meta.get("title", result_title),
            author=meta.get("authors", ""),
            year=meta.get("year", ""),
            venue=meta.get("venue", ""),
            summary=summary,
            contrib=contrib,
            method=method,
            pros_cons=pros_cons,
            terms=terms,
        )
        print(f"      ✓ 报告组装完成，共 {len(report_md)} 字符")
    except Exception as e:
        print(f"❌ 报告组装失败: {e}")
        return 1

    # 第四步：本地保存
    safe_title = "".join(c if c.isalnum() or c in "._-" else "_" for c in title)[:50]
    local_path = save_report_locally(report_md, f"report_{safe_title}.md")
    print(f"[4/5] ✓ 报告已本地保存: {local_path}")

    # 第五步：飞书发布
    if not no_publish:
        print(f"[5/5] 正在发布到飞书...")
        try:
            publish_result = publish_report(report_md, title)
            if publish_result.startswith("http"):
                print(f"      ✓ 飞书文档已发布: {publish_result}")
            else:
                print(f"      ✓ 已保存到本地备用: {publish_result}")
        except Exception as e:
            print(f"      ⚠ 飞书发布失败（报告已本地保存）: {e}")
    else:
        print(f"[5/5] 跳过发布（--no-publish）")

    print("\n✅ 论文速读完成！")
    if not no_analysis and result_dict:
        print(f"\n{'─'*50}")
        print("📝 摘要: ", summary[:200], "..." if len(summary) > 200 else "")
    return 0


def run_question(text: str, question: str):
    """论文追问模式。"""
    print(f"💬 问题: {question}")
    print(f"⏳ 正在分析...")
    try:
        answer = ask_question(text, question)
        print(f"\n{'─'*50}")
        print(answer)
        print(f"{'─'*50}")
    except Exception as e:
        print(f"❌ 追问失败: {e}")
        return 1
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="论文速读器 - 英文论文一键解读",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python cli_main.py --pdf paper.pdf
  python cli_main.py --pdf paper.pdf --title "Attention Is All You Need"
  python cli_main.py --text "论文全文..." --title "论文标题"
  python cli_main.py --pdf paper.pdf --question "这篇论文的方法有什么局限？"
  python cli_main.py --pdf paper.pdf --no-publish
  python cli_main.py --pdf paper.pdf --output my_report.md
        """
    )

    parser.add_argument("--pdf", "-p", type=str, help="PDF 论文文件路径")
    parser.add_argument("--text", "-t", type=str, help="论文纯文本内容")
    parser.add_argument("--title", type=str, help="论文标题（可选）")
    parser.add_argument("--question", "-q", type=str, help="向论文提问（追问模式）")
    parser.add_argument("--output", "-o", type=str, help="输出文件路径（可选）")
    parser.add_argument("--no-publish", action="store_true", help="跳过飞书发布")
    parser.add_argument("--no-analysis", action="store_true", help="跳过 LLM 分析")
    parser.add_argument("--extract-only", action="store_true", help="仅提取 PDF 文本")
    parser.add_argument("--from-analysis", type=str, help="从 Claude Code 生成的分析 JSON 文件构建报告（跳过 API 调用）")

    args = parser.parse_args()

    if args.from_analysis:
        return run_pipeline(
            from_analysis=args.from_analysis, title=args.title or "来自Claude分析",
            output=args.output, no_publish=args.no_publish,
        )

    if args.extract_only and args.pdf:
        try:
            raw = extract_pdf_text(args.pdf)
            text = clean_text(raw)
            print(text)
            return 0
        except Exception as e:
            print(f"❌ 提取失败: {e}")
            return 1

    if args.question:
        if args.pdf:
            try:
                raw = extract_pdf_text(args.pdf)
                text = clean_text(raw)
            except Exception as e:
                print(f"❌ PDF 提取失败: {e}")
                return 1
        elif args.text:
            text = args.text
        else:
            print("❌ 追问模式需要 --pdf 或 --text 提供论文内容")
            return 1
        return run_question(text, args.question)

    if args.pdf:
        return run_pipeline(
            pdf_path=args.pdf, title=args.title,
            output=args.output, no_publish=args.no_publish,
            no_analysis=args.no_analysis
        )
    elif args.text:
        return run_pipeline(
            text=args.text, title=args.title or "手动粘贴",
            output=args.output, no_publish=args.no_publish,
            no_analysis=args.no_analysis
        )
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())

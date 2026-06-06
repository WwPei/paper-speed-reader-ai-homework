# CLAUDE.md - 论文速读器项目配置

## 项目概述

论文速读器（PaperSpeedReader）是一套 AI 驱动的英文论文一键解读工具链。用户上传 PDF 或粘贴论文文本后，自动生成包含中文摘要、核心贡献、方法框架、优缺点分析的结构化报告，并归档到飞书文档。

## 技术架构

```
用户输入 → Python CLI/Webhook → DeepSeek API 分析 → 报告组装 → 飞书文档发布
                                    ↑
                              Claude Code 编排层
```

核心模块：
- `src/pdf_extractor.py` - PyMuPDF 提取 PDF 纯文本
- `src/paper_analyzer.py` - DeepSeek API 调用，多维度分析
- `src/report_builder.py` - Markdown 报告组装
- `src/feishu_publisher.py` - 飞书 API 创建文档 / 本地保存
- `src/prompts.py` - 7 组 Prompt 模板
- `cli/cli_main.py` - 一站式 CLI 入口

## 环境要求

- Python 3.10+
- DeepSeek API Key（或 Claude API Key）
- 飞书应用凭证（App ID + App Secret）

## 初始化

```powershell
cd f:\期末\ai_智能体构建\论文速读器
pip install -r requirements.txt
```

配置 `.env` 文件（项目根目录）：
```
DEEPSEEK_API_KEY=sk-你的key
DEEPSEEK_BASE_URL=https://api.deepseek.com
FEISHU_APP_ID=飞书AppID
FEISHU_APP_SECRET=飞书AppSecret

# 安全配置（推荐！防止伪造请求）
FEISHU_VERIFICATION_TOKEN=飞书事件订阅页面的Verification Token
FEISHU_ENCRYPT_KEY=飞书事件订阅页面的Encrypt Key（可选，开启加密则必填）
```

## 常用命令

### 一键分析（PDF 模式）
```powershell
python cli/cli_main.py --pdf path/to/paper.pdf --title "论文标题"
```

### 纯文本分析（不依赖 PDF）
```powershell
python cli/cli_main.py --text "论文全文内容..." --title "论文标题"
```

### Claude Code 分析模式（无需 DeepSeek API Key）

看到用户需要分析论文时，按以下流程操作：

1. **提取文本**：
   ```powershell
   python cli/cli_main.py --pdf paper.pdf --extract-only > output/paper_text.txt
   ```

2. **Claude Code 分析**：读取 `prompts/claude_analysis.txt` 模板，将 `{paper_text}` 替换为
   提取的论文文本，执行分析，将输出的 JSON 保存到 `output/analysis.json`

3. **构建报告 + 发布**：
   ```powershell
   python cli/cli_main.py --from-analysis output/analysis.json --title "论文标题"
   ```

### 仅提取文本（调试用）
```powershell
python cli/cli_main.py --pdf paper.pdf --extract-only
```

### 跳过飞书发布（本地测试）
```powershell
python cli/cli_main.py --pdf paper.pdf --no-publish
```

### 追问模式
```powershell
python cli/cli_main.py --pdf paper.pdf --question "这篇论文的方法有什么局限？"
```

### 启动 Webhook 服务（替代 Coze，本地测试）
```powershell
python webhook_server.py
```
然后用 ngrok 暴露公网：`ngrok http 5000`

### 安全配置（飞书事件订阅）

启动服务时会显示当前安全模式：
- **未启用（不安全）**：未配置 VERIFICATION_TOKEN，不校验请求来源
- **仅签名**：已配置 VERIFICATION_TOKEN，会验证 SHA256 签名
- **加密+签名**：已配置 ENCRYPT_KEY，会 AES 解密请求体 + 签名验证

配置步骤见下方「飞书安全密钥获取方法」。

### 运行测试
```powershell
python -m pytest tests/ -v
```

## Claude Code 执行论文速读任务的流程

当用户要求 Claude Code "分析这篇论文"时，按以下步骤执行：

1. **确认输入**：PDF 路径还是纯文本？
2. **安装依赖**（首次）：`pip install -r requirements.txt`
3. **检查配置**：确认 `.env` 中 DEEPSEEK_API_KEY 已设置
4. **执行分析**：调用 `python cli/cli_main.py --pdf/--text ... --no-publish`
5. **检查结果**：查看 `output/` 目录下的报告文件
6. **发布到飞书**（可选）：移除 --no-publish 重新运行，或直接调用 `src/feishu_publisher.py`

## 常见问题排查

| 症状 | 检查点 | 命令 |
|------|--------|------|
| PDF 提取失败 | PyMuPDF 是否安装 | `pip install PyMuPDF` |
| API 调用失败 | DeepSeek Key 是否正确 | 检查 `.env` 文件 |
| 分析结果为乱码 | Windows 编码 | 已内置 UTF-8 修复 |
| 飞书发布失败 | App ID/Secret 是否正确 | 检查 `.env` 文件 |
| 报告内容空 | Prompt 是否匹配 | 查看 `src/prompts.py` |
| Webhook 403 签名错误 | VERIFICATION_TOKEN 是否正确 | 检查 `.env` 与飞书后台是否一致 |
| Webhook 403 解密失败 | ENCRYPT_KEY 是否正确 | 完整复制飞书后台的 Encrypt Key |

## 飞书安全密钥获取方法

1. 打开 **飞书开放平台** → 你的应用 → 左侧菜单「事件与回调」
2. 三个区域中找密钥：
   - **事件配置**：页面顶部附近有 `Verification Token`（添加事件后才会显示）
   - **加密策略**：页面下方，开启加密后能看到 `Encrypt Key`
3. 复制到 `.env` 文件中：
   ```
   FEISHU_VERIFICATION_TOKEN=xxxxxx
   FEISHU_ENCRYPT_KEY=xxxxxx（完整复制，不要漏字符）
   ```
4. 重启 `webhook_server.py`，观察启动日志确认安全模式已生效

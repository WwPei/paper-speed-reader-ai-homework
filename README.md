# 论文速读器 (PaperSpeedReader)

AI 驱动的英文学术论文一键解读工具。上传 PDF 或粘贴论文文本，自动生成包含中文摘要、核心贡献、方法框架、优缺点分析的结构化报告，并归档到飞书文档。

## 架构

```
用户 → 飞书 Bot → lark-cli WebSocket 长连接 → Python 消息处理器
                                                    ↓
飞书文档 ← 报告组装 ← DeepSeek API 多维度分析 ← 论文文本提取
```

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置

```bash
cp .env.example .env
```

编辑 `.env`，填入：

```env
DEEPSEEK_API_KEY=sk-你的key
DEEPSEEK_BASE_URL=https://api.deepseek.com
FEISHU_APP_ID=cli_你的AppID
FEISHU_APP_SECRET=你的AppSecret
```

### 3. 配置飞书长连接

```bash
lark-cli config init --app-id cli_xxx --app-secret-stdin
```

在飞书开放平台 → 事件与回调 → 添加「接收消息」事件。

### 4. 启动

```bash
python bot_processor.py
```

## CLI 模式（无需飞书）

```bash
# PDF 分析
python cli/cli_main.py --pdf paper.pdf --title "论文标题"

# 纯文本分析
python cli/cli_main.py --text "论文内容..." --title "论文标题"

# 仅提取文本
python cli/cli_main.py --pdf paper.pdf --extract-only
```

## 项目结构

```
论文速读器/
├── bot_processor.py      # 飞书长连接 Bot 入口
├── cli/cli_main.py       # CLI 命令行入口
├── src/
│   ├── paper_analyzer.py  # DeepSeek API 分析
│   ├── report_builder.py  # Markdown 报告组装
│   ├── feishu_publisher.py # 飞书文档发布
│   ├── pdf_extractor.py   # PDF 文本提取
│   ├── prompts.py         # Prompt 模板
│   └── config.py          # 配置加载
├── tests/                 # 单元测试
└── .env.example           # 环境变量模板
```

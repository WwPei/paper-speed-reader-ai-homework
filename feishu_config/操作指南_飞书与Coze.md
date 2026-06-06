# 飞书开放平台 & Coze 操作指南

---

## 第一部分：飞书开放平台 (open.feishu.cn)

### 1.1 创建飞书应用

1. 打开浏览器访问 **https://open.feishu.cn**
2. 使用你的飞书账号登录
3. 点击左侧菜单「开发者后台」→「创建企业自建应用」
4. 填写应用信息：
   - **应用名称**：论文速读器
   - **应用描述**：帮助研究生快速解读英文论文的 AI 智能体
   - **应用图标**：上传一个图标（可选）
5. 点击「创建」

### 1.2 获取凭证

创建完成后，进入应用详情页：

1. 左侧菜单 →「凭证与基础信息」
2. 复制 **App ID** 和 **App Secret**
3. 在项目根目录创建 `.env` 文件：

```bash
# .env 文件内容
DEEPSEEK_API_KEY=你的DeepSeek_API_Key
DEEPSEEK_BASE_URL=https://api.deepseek.com

FEISHU_APP_ID=你的App_ID
FEISHU_APP_SECRET=你的App_Secret
```

### 1.3 开启机器人能力

1. 左侧菜单 →「添加应用能力」→ 找到「机器人」→ 点击「添加」
2. 配置机器人：
   - **消息卡片请求网址**：暂时留空（后续接入 Coze 时填写）
   - **可用范围**：选择「全体成员」或「仅应用创建者」（测试阶段选自己即可）

### 1.4 申请 API 权限

1. 左侧菜单 →「权限管理」
2. 搜索并开通以下权限：

| 权限名称 | 用途 | 状态 |
|----------|------|------|
| `docs:document` | 创建和写入飞书文档 | 需申请 |
| `drive:drive` | 读取用户上传的文件（PDF） | 需申请 |
| `im:message` | 机器人接收和发送消息 | 需申请 |
| `im:message:send_as_bot` | 以机器人身份发送消息 | 需申请 |
| `bitable:app` | 操作多维表格 | 需申请（可选） |

3. 点击「批量开通」→ 等待审核通过（通常 1-2 分钟）

### 1.5 发布应用

1. 左侧菜单 →「版本管理与发布」
2. 点击「创建版本」→ 填写版本号（如 0.0.1）和更新说明
3. 点击「保存」→「申请发布」
4. 等待审批通过（自己创建的应用通常秒批）

### 1.6 测试机器人

1. 在飞书客户端搜索你的应用名称
2. 发送任意消息，如果机器人有回复（即使是默认回复），说明配置成功
3. 此时机器人还不能"读懂论文"，需要接入 Coze 工作流

---

## 第二部分：Coze (coze.cn)

### 2.1 注册与登录

1. 访问 **https://www.coze.cn**
2. 使用飞书账号 / 手机号注册登录
3. 进入 Coze 控制台

### 2.2 创建 Bot

1. 点击「创建 Bot」
2. 填写：
   - **Bot 名称**：论文速读助手
   - **Bot 描述**：上传论文 PDF，自动生成结构化中文解读报告
   - **图标**：自选
3. 点击「确认」

### 2.3 配置 Bot 的人设与模型

进入 Bot 编辑页 → 「人设与回复逻辑」：

```
你是一个专业的学术论文解读助手。你的任务是：
1. 收到用户上传的论文 PDF 或论文文本
2. 自动分析论文结构（摘要、引言、方法、实验、结论）
3. 生成包含以下内容的中文解读报告：
   - 300 字中文摘要
   - 3-5 条核心贡献
   - 方法框架梳理
   - 优缺点分析
   - 关键术语解释
4. 将报告发布到飞书文档
5. 支持用户对论文内容的追问
```

### 2.4 配置模型

1. 右侧「模型设置」→ 选择默认模型
2. **推荐选择**：
   - 如果有 DeepSeek V4 选项：选择 DeepSeek-V4
   - 如果没有：选择「豆包 1.5 Pro」或「通义千问 Max」
3. 如果找不到 DeepSeek，可以通过「自定义模型」添加：
   - 访问 [DeepSeek 开放平台](https://platform.deepseek.com)
   - 获取 API Key
   - 在 Coze 中添加自定义模型端点

> 💡 **提示**：Coze 免费版已包含豆包、通义千问等模型，论文分析能力够用。

### 2.5 构建工作流

进入 Bot 编辑页 → 点击「工作流」→「创建工作流」

#### 节点 1：开始节点
- 输入变量：`paper_content`（类型：文本）

#### 节点 2：LLM 节点（章节识别）
- 模型：DeepSeek-Flash（或豆包 1.5 Pro）
- 输入：`{{paper_content}}`
- Prompt：项目计划中的 `CHAP_DETECT_PROMPT`

#### 节点 3-7：五个并行 LLM 节点
- 全部使用 DeepSeek-Flash（或豆包 1.5 Pro）
- 分别执行：摘要、贡献、方法、优缺点、术语
- Prompt 参考 `prompts/` 目录下的模板文件

#### 节点 8：代码节点（报告组装）
```python
def main(args):
    summary = args.get("summary", "")
    contrib = args.get("contrib", "")
    method = args.get("method", "")
    pros_cons = args.get("pros_cons", "")
    terms = args.get("terms", "")
    
    report = f"""# 论文速读报告

## 中文摘要
{summary}

## 核心贡献
{contrib}

## 方法框架
{method}

## 优缺点分析
{pros_cons}

## 关键术语
{terms}
"""
    return {"report": report}
```

#### 节点 9：飞书插件节点
- 选择「飞书文档」插件
- 操作：创建文档
- 标题：论文标题
- 内容：`{{节点8.report}}`

#### 节点 10：结束节点
- 输出：文档链接 + 摘要

### 2.6 连接飞书机器人 + Coze

1. 在 Coze Bot 页面 → 点击「发布」
2. 选择发布渠道 →「飞书」
3. 按照提示完成飞书应用的 Webhook 配置：
   - 复制 Coze 提供的 Webhook URL
   - 回到 open.feishu.cn → 你的应用 →「机器人」→「消息卡片请求网址」
   - 粘贴 Webhook URL
   - 保存

4. 回到 Coze → 点击「发布」

### 2.7 测试完整链路

1. 在飞书中找到你的机器人
2. 发送一篇论文 PDF 文件
3. 观察机器人是否：
   - ✅ 回复确认消息
   - ✅ 生成解读报告
   - ✅ 在飞书文档中创建报告

---

## 第三部分：本地 CLI 测试（不依赖飞书/Coze）

如果你暂时不想配置飞书和 Coze，也可以先用本地 CLI 测试：

```bash
# 1. 安装依赖
cd f:\期末\ai_智能体构建\论文速读器
pip install -r requirements.txt

# 2. 配置 DeepSeek API Key
# 创建 .env 文件，写入：DEEPSEEK_API_KEY=你的Key

# 3. 运行（无 PDF 时用 --text 模式）
python cli\cli_main.py --text "Attention Is All You Need..." --title "Transformer论文"

# 4. PDF 模式
python cli\cli_main.py --pdf path\to\paper.pdf

# 5. 只提取不看
python cli\cli_main.py --pdf paper.pdf --extract-only

# 6. 只看不发布飞书
python cli\cli_main.py --pdf paper.pdf --no-publish
```

---

## 第四部分：关于 Coze 订阅 (coze.cn/subscription)

### 是否需要付费？

| 功能 | 免费版 | Pro 版 (¥59/月) |
|------|--------|-----------------|
| Bot 创建 | ✅ 无限 | ✅ |
| 工作流节点 | ✅ 有限 | ✅ 更多 |
| 豆包/通义千问 | ✅ 可用 | ✅ |
| DeepSeek 模型 | ⚠️ 视版本而定 | ✅ |
| Claude 模型 | ❌ 不可用 | ✅ |
| API 调用量 | 100次/天 | 更高限额 |

### 建议

- **写作业用免费版足够**：豆包 1.5 Pro 的论文理解能力完全够用
- 如果想用 DeepSeek：可以通过 Coze 代码节点直接调用 DeepSeek API
- 如果预算允许：开一个月 Pro (¥59)，体验更完整

---

## 第五部分：常见问题

### Q: 飞书机器人不回复？
- 检查应用是否已发布
- 检查机器人能力是否开启
- 检查 Webhook URL 是否正确配置

### Q: Coze 工作流执行失败？
- 检查各节点的输入变量是否匹配
- 检查飞书插件是否已授权
- 查看工作流日志排查错误节点

### Q: 本地 CLI 无法连接 DeepSeek？
- 检查 `.env` 文件中 API Key 是否正确
- 检查网络是否能访问 `https://api.deepseek.com`
- 检查 API Key 是否还有余额

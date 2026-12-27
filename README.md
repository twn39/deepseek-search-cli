# deepseek-search-cli

<p align="left">
  <a href="https://pypi.org/project/deepseek-search-cli/"><img src="https://img.shields.io/pypi/v/deepseek-search-cli?color=2563eb&logo=pypi&logoColor=white" alt="PyPI Version"></a>
  <a href="https://pypi.org/project/deepseek-search-cli/"><img src="https://img.shields.io/pypi/pyversions/deepseek-search-cli?color=0f766e&logo=python&logoColor=white" alt="Python Versions"></a>
  <a href="https://github.com/twn39/deepseek-search-cli/releases"><img src="https://img.shields.io/github/v/release/twn39/deepseek-search-cli?color=1f2937&logo=github" alt="GitHub Release"></a>
  <a href="https://opensource.org/licenses/MIT"><img src="https://img.shields.io/badge/License-MIT-16a34a.svg" alt="License: MIT"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json" alt="Ruff"></a>
  <a href="skills/deepseek-search/SKILL.md"><img src="https://img.shields.io/badge/Agent%20Skills-Ready-6d28d9" alt="Agent Skills"></a>
</p>

基于 `httpx` 与 `typer` 构建的 DeepSeek 官方 **Search** 与 **Fetch** API 命令行工具及 Python SDK。支持网页搜索、以文搜图 / 以图搜图、网页正文 Markdown 提取以及严格的 Unix 标准流管道组合，适用于日常终端检索、RAG 数据管线与 AI Coding Agent 工作流。

[快速开始](#快速开始) · [配置与认证](#配置与认证) · [命令行参考](#命令行参考) · [AI Agent 技能](#ai-agent-技能) · [Python SDK](#python-sdk) · [状态码参考](#状态码与限速参考)

> 官方接口规范：[网页搜索与抓取指南](https://api-docs.deepseek.com/zh-cn/guides/search) · [Search API Reference](https://api-docs.deepseek.com/zh-cn/api/search) · [Fetch API Reference](https://api-docs.deepseek.com/zh-cn/api/fetch)

---

## 核心特性

| 能力模块 | 说明 |
| :--- | :--- |
| **网页搜索 (`search`)** | 调用 `POST /v1/tools/search`，支持高级搜索语法参数、持久化站点黑名单、`--min-score` / `--min-authority` 前置过滤与 `--fetch-top` 联动抓取 |
| **图片搜索 (`image-search`)** | 完整支持以文搜图（`text_to_image`）与以图搜图（`image_to_image`），自动识别图片 URL 或本地文件（纯标准库校验 JPEG/PNG/GIF/WebP 与 32 MiB 上限），支持相对区域裁剪 |
| **网页抓取 (`fetch`)** | 调用 `POST /v1/tools/fetch` 提取干净 Markdown；支持省略 `https://`、单/多位置参数并发抓取、`stdin` 管道输入与可调并发度（`--workers`） |
| **Unix 管道友好** | 严格分离 `stdout`（纯数据：`markdown` / `json` / `urls` / `raw`）与 `stderr`（进度与错误），避免富文本折行或标记干扰下游脚本 |
| **安全配置管理** | 支持 4 级凭据解析（CLI > 环境变量 > `.env` > `~/.config/deepseek-search/config.json`），所有凭据文件均以原子方式 `0o600` 权限写入 |
| **Python SDK 与 Agent 技能** | 导出强类型 `DeepSeekClient` 与数据模型，支持 Python 3.11–3.15；内置标准 `SKILL.md`，一键安装至主流 AI Agent 平台 |

---

## 快速开始

### 安装

推荐使用 `uv` 全局安装为命令行工具，或在项目中作为依赖引入：

```bash
# 全局 CLI 安装（推荐）
uv tool install deepseek-search-cli

# 或使用 pip 安装
pip install deepseek-search-cli

# 本地源码开发安装
uv pip install -e .
```

安装完成后，系统将同时注册 `deepseek-search` 与简写命令 `ds-search`。

### 三步上手

```bash
# 1. 交互式安全配置 API Key（隐藏输入并自动在线校验）
ds-search config login

# 2. 搜索网页（默认输出结构化 Markdown）
ds-search search "DeepSeek V4 架构" --count 5

# 3. 抓取网页为干净 Markdown 正文（可省略 https://）
ds-search fetch "api-docs.deepseek.com/zh-cn/guides/search" --format raw
```

---

## 配置与认证

API Key 与 Base URL 遵循以下 4 级优先级（由高到低）：

1. 命令行参数：`--api-key` / `--base-url`
2. 系统环境变量：`DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL`
3. 本地 `.env` 文件（自动向上查找当前目录与祖先目录）
4. 全局配置文件：`$XDG_CONFIG_HOME/deepseek-search/config.json`（默认 `~/.config/deepseek-search/config.json`）

### 常用配置命令

| 命令 | 说明 |
| :--- | :--- |
| `ds-search config login [KEY] [--local] [--no-check]` | 保存 API Key（省略参数时以密文交互输入，支持 `--local` 写入当前目录 `.env`） |
| `ds-search config status` | 查看当前生效凭据来源、脱敏 Key、Base URL 与在线连通性 |
| `ds-search config show` / `config path` | 查看完整配置摘要或输出配置文件绝对路径 |
| `ds-search config set [--api-key] [--base-url] [--local]` | 非交互更新指定配置项 |
| `ds-search config logout` | 清除全局配置文件中保存的 API Key |
| `ds-search config blacklist default` | 一键应用推荐黑名单（默认排除 `csdn.net`） |
| `ds-search config blacklist add / remove / list / clear` | 管理全局排除站点黑名单（环境变量 `DEEPSEEK_EXCLUDE_SITES` 优先级更高） |

---

## 命令行参考

### 1. 网页搜索：`search`

```bash
# 基础搜索（默认输出 Markdown）
ds-search search "Python 3.15 新特性" --count 5

# 组合搜索语法与过滤参数
ds-search search "DeepSeek" --site github.com --site huggingface.co --lang zh --after 2025

# 传递原始问题辅助重排（不稀释关键词匹配）
ds-search search "DeepSeek Search 计费" -q "DeepSeek 搜索 API 现在的调用价格和计费条件是什么？"

# 先按评分与权威度过滤，再并发抓取前 3 篇全文（节省 Fetch 调用次数）
ds-search search "DeepSeek RAG" --count 10 --min-score 1.5 --min-authority 3 --fetch-top 3

# 单次跳过持久化黑名单
ds-search search "某个技术帖子" --no-blacklist
```

#### 常用选项

| 选项 | 简写 | 说明 |
| :--- | :--- | :--- |
| `--count` | `-c` | 返回条数（`1–50`，默认 `10`） |
| `--need-content` | `-C` | 在搜索响应中直接提取网页正文 |
| `--fetch-top` | `-F` | 搜索后对前 N 条结果联动调用 Fetch 抓取全文（`0–10`） |
| `--min-score` | — | 过滤低于指定相关性评分的结果（`0.0–3.0`，`>= 1.5` 为优质） |
| `--min-authority` | — | 过滤低于指定权威度等级的结果（`0–4`，`>= 3` 为极权威） |
| `--site` / `--exclude-site` | — | 限定或排除站点（可重复指定；显式 `--site` 自动覆盖同名黑名单） |
| `--lang` / `--after` / `--before` | — | 按语言（如 `zh,en`）与发布日期（如 `2025-01-01`）筛选 |
| `--format` | `-f` | 输出格式：`markdown`（默认）、`rich`、`table`、`json`、`urls` |
| `--summary` / `--snippet` | — | 优先展示 600–800 字模型长摘要或短摘要（默认 `--summary`） |
| `--output` | `-o` | 将结果保存至指定文件 |
| `--retries` / `--timeout` | — | 瞬态错误重试次数（`0–5`，默认 `2`）与超时秒数（默认 `30.0`） |

---

### 2. 图片搜索：`image-search`

根据输入自动切换模式：仅提供关键词时执行**以文搜图**（`text_to_image`）；提供 `--image` 时执行**以图搜图**（`image_to_image`）。

```bash
# 以文搜图
ds-search image-search "DeepSeek V4 架构图" --count 5

# 以图搜图（远程图片 URL + 相对裁剪区域 x_min,y_min,x_max,y_max + 辅助关键词）
ds-search image-search "同风格海报" \
  --image "https://example.com/poster.webp" \
  --region "0.15,0.10,0.85,0.90"

# 以图搜图（本地图片，自动校验 JPEG/PNG/GIF/WebP 魔数并编码为纯 Base64）
ds-search image-search --image ./diagram.png --format json

# 仅输出图片链接列表，便于下游脚本下载
ds-search image-search "极简暗色终端配色" -c 5 -f urls
```

> 支持的本地图片格式为 JPEG、PNG、GIF（取首帧）与 WebP，单张不超过 32 MiB；响应中的图片临时外链有效期为 7 天，且支持 `--min-score`、`--min-authority`、`--need-content`、`--format` 与 `--output`。

---

### 3. 网页抓取：`fetch`

```bash
# 抓取单个或多个网页（自动补齐 https://）
ds-search fetch "deepseek.com"
ds-search fetch "deepseek.com" "api-docs.deepseek.com/zh-cn/guides/search" --workers 4

# 输出原始 Markdown 文本或结构化 JSON，并可选写入文件
ds-search fetch "https://example.com/article" --format raw -o article.md
ds-search fetch "https://example.com/article" --format json

# Unix 管道组合：搜索高分结果 -> 抽取链接 -> 并发抓取全文
ds-search search "Swift 并发模型" -c 5 --min-score 1.5 -f urls | ds-search fetch - --format raw --workers 5
```

> 批量抓取时自动保持输入顺序；若部分 URL 失败，成功内容仍会完整输出至 `stdout`，失败明细输出至 `stderr`，且进程返回非零退出码以便脚本感知异常。

---

## AI Agent 技能

本项目内置符合 Agent Skills 规范的 [SKILL.md](skills/deepseek-search/SKILL.md)，可一键安装至主流 AI 编程助手（Antigravity / Gemini、Claude Code、Cursor、Codex、Crush）：

```bash
# 安装至所有支持平台（用户全局）
ds-search skills install

# 快捷别名，仅安装至指定平台
ds-search install-skill --target claude,cursor

# 仅安装至当前项目目录（项目级隔离）
ds-search skills install --local --target claude
```

---

## Python SDK

```python
from pathlib import Path
from deepseek_search_cli import DeepSeekClient

with DeepSeekClient() as client:
    # 1. 网页搜索（单次请求同步获取正文）
    search_res = client.search(
        "DeepSeek V4 site:github.com",
        count=5,
        need_content=True,
    )
    for item in search_res.results:
        print(f"[{item.rerank_score:.2f}] {item.title} -> {item.url}")

    # 2. 图片搜索（以文搜图 / 以图搜图）
    img_res = client.search_images("DeepSeek V4 发布海报", count=3)
    similar_res = client.search_images(
        "同风格设计",
        image_path=Path("./sample.png"),
        region={"x_min": 0.1, "y_min": 0.1, "x_max": 0.9, "y_max": 0.9},
    )

    # 3. 单页抓取与保序并发批量抓取
    page = client.fetch("api-docs.deepseek.com/zh-cn/guides/search")
    batch = client.fetch_many(
        ["https://example.com/1", "https://example.com/2"],
        max_workers=5,
    )
    for url, res in batch:
        if not isinstance(res, Exception):
            print(f"{url}: {res.title} ({len(res.content)} chars)")
```

---

## 开发与测试

```bash
# 同步开发依赖
uv sync

# 运行全部单元测试
uv run python -m unittest discover tests -v

# 代码规范与静态类型检查
uv run ruff check .
uv run ruff format --check .
uv run ty check
```

---

## 状态码与限速参考

| HTTP 状态码 | 含义 | 处理建议 |
| :--- | :--- | :--- |
| `400` | 请求参数不合法或未通过内容审核 | 检查 `query`（1–10,000 字符）、`count`（1–50）、图片格式与大小限制 |
| `401` | API Key 缺失或无效 | 运行 `ds-search config status` 核对当前生效凭据 |
| `402` | 账号余额不足 | 前往 DeepSeek 控制台充值后重试 |
| `403` | Fetch 请求被安全策略拒绝 | 目标站点或系统策略限制访问 |
| `404` | Fetch 未能提取可用网页正文 | 链接不可达、被目标站点拦截或页面无可提取 Markdown |
| `408` / `504` | 请求或下游超时 | 客户端将自动指数退避重试，也可适当调大 `--timeout` |
| `429` | 超过账号或目标域名 QPS 限制 | Search 限制 100 QPS，Fetch 限制 25 QPS；自动遵循 `Retry-After`，必要时降低 `--workers` |
| `500` / `503` | 服务端临时错误或繁忙 | 客户端将自动重试，若持续失败请稍后再试 |

---

## 更多作品

<p align="left">
  <a href="https://apps.apple.com/app/id6802915035"><picture><source media="(prefers-color-scheme: dark)" srcset="https://bitsbyteslab.com/badges/espresso-card-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://bitsbyteslab.com/badges/espresso-card-light.svg" /><img alt="Download Espresso for iOS on the App Store — by bitsbyteslab" src="https://bitsbyteslab.com/badges/espresso-card-dark.svg" width="48%" /></picture></a>&nbsp;&nbsp;<a href="https://apps.apple.com/app/id6849510458"><picture><source media="(prefers-color-scheme: dark)" srcset="https://bitsbyteslab.com/badges/photocleaner-card-dark.svg" /><source media="(prefers-color-scheme: light)" srcset="https://bitsbyteslab.com/badges/photocleaner-card-light.svg" /><img alt="Download PhotoCleaner for iOS on the App Store — by bitsbyteslab" src="https://bitsbyteslab.com/badges/photocleaner-card-dark.svg" width="48%" /></picture></a>
</p>

## 许可证

本项目基于 [MIT License](https://opensource.org/licenses/MIT) 开源。

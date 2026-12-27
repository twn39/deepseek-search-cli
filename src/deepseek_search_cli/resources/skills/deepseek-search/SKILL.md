---
name: deepseek-search
description: Search the live web and extract clean Markdown content using DeepSeek Search and Fetch APIs. Use when the user asks to search the web (搜索, 网络搜索, 查资料, 检索最新信息), look up real-time news, documentation or benchmarks, or fetch/scrape web page content into structured Markdown.
compatibility: Python 3.11+, deepseek-search CLI
metadata:
  version: 1.1.1
  tags:
    - search
    - web-retrieval
    - deepseek
    - fetch
    - scraping
---

# DeepSeek Search & Fetch Skill

`deepseek-search` (executable: `deepseek-search` or `ds-search`) is a token-efficient CLI tool and Python client for DeepSeek's native Search (`POST /v1/tools/search`) and Fetch (`POST /v1/tools/fetch`) APIs.

It provides real-time web search with rerank scores (`>= 1.5` is high quality) and authority ratings (`0..4`), full webpage extraction into clean Markdown, and Unix pipeline stream composability.

---

## 📦 Prerequisites & Installation Check

Before running any command, check whether `deepseek-search` (`deepseek-search-cli`) is already installed:

```bash
command -v deepseek-search >/dev/null 2>&1 || command -v ds-search >/dev/null 2>&1
```

If it is **not** installed, install it first:

```bash
uv tool install deepseek-search-cli

# 或使用 pip 安装
pip install deepseek-search-cli
```

---

## ⚡ Quick Start for AI Agents

Run via CLI directly:

```bash
# 1. Search the web (returns structured Markdown by default)
deepseek-search search "DeepSeek V4 architecture and release date"

# 2. Search AND extract full webpage text in a SINGLE API call (Most token/cost efficient for RAG!)
deepseek-search search "FastAPI lifespan handlers" --count 3 --need-content

# 3. Deep Markdown webpage fetch (URL protocol https:// is auto-completed if omitted)
deepseek-search fetch "https://docs.deepseek.com" --format raw

# 4. Unix Pipeline: Search then concurrently fetch top 3 pages
deepseek-search search "Swift modern concurrency" -c 3 -f urls | deepseek-search fetch - --format raw
```

---

## 🛠️ Key Commands & Best Practices

### 1. `deepseek-search search <query>`

Search web results using DeepSeek's native search engine.

| Option | Flag | Description |
|---|---|---|
| `--count` | `-c` | Number of results (1~50, default: `10`). |
| `--need-content` | `-C` | **Recommended for Agents**: Extracts full web text within the search response without extra API round-trips. |
| `--fetch-top` | `-F` | Automatically performs deep Markdown conversion on top N results concurrently (1~10). |
| `--format` | `-f` | Output format: `markdown` (default), `json` (for programmatic parsing), `urls` (for piping), `table`, `rich`. |
| `--ori-question` | `-q` | Triggering user question (1~10000 chars) to refine search intent. |
| `--output` | `-o` | Save output to file. |

#### Advanced Search Syntax & Blacklist Operators
Operators can be written directly in the query or via dedicated flags:
- `site:domain.com`: Restrict to domain (e.g. `--site github.com`).
- `-site:domain.com`: Exclude domain (e.g. `--exclude-site csdn.net`).
- Persistent Blacklist:
  - Apply curated default blacklist: `deepseek-search config blacklist default` (excludes `csdn.net`)
  - Add domain: `deepseek-search config blacklist add csdn.net` (automatically appended to all future searches)
  - List domains: `deepseek-search config blacklist list`
  - Clear domains: `deepseek-search config blacklist clear`
  - Bypass blacklist for a single query: `deepseek-search search "..." --no-blacklist`
- `lang:zh` or `lang:en,zh`: Restrict language (e.g. `--lang zh`).
- `after:YYYY[-MM-DD]`: Restrict to pages published after date (e.g. `--after 2025`).
- `before:YYYY[-MM-DD]`: Restrict to pages published before date.

```bash
# Example: Restrict to official docs published in 2025 while excluding spam
deepseek-search search "uv package manager" --site docs.astral.sh --after 2025
```

#### Query Craft & Length Limit (10,000 Chars)

DeepSeek Search API allows up to **10,000 Unicode characters** for both `query` and `ori_question`, while search relevance still benefits strongly from concise, high-signal queries:

- **Best Practices for AI Agents**:
  1. **Distill, don't dump**: Do NOT paste whole conversational requests, full exception stack traces, or long code snippets into `<query>`. Distill to 3~6 high-signal keywords and exact symbols (e.g. `"AVCaptureDevice" "isAdjustingFocus" KVO`).
  2. **Use `--ori-question` for semantic context**: Pass the user's fuller question via `-q` to steer re-ranking without diluting keyword matching:
     ```bash
     deepseek-search search "AVCaptureDevice focus KVO" -q "How to observe camera focus state changes in AVFoundation?"
     ```
  3. **Use `--site` or `--no-blacklist` intentionally**: Explicitly passing `--site domain.com` automatically overrides `domain.com` in the persistent blacklist for that query, and `--no-blacklist` disables all persistent blacklist operators for a single call.

---

### 2. `deepseek-search image-search [query]`

Search images using DeepSeek's `text_to_image` and `image_to_image` APIs:

```bash
# Text-to-image search
deepseek-search image-search "DeepSeek V4 architecture diagram" --count 5

# Image-to-image search (accepts HTTP(S) URL or local JPEG/PNG/GIF/WebP <= 32 MiB)
deepseek-search image-search "similar style" --image ./sample.png --region "0.1,0.1,0.9,0.9"
```

---

### 3. `deepseek-search fetch [url ...]`

Fetch and convert one or multiple webpages into clean, LLM-optimized Markdown.

- **URL Protocol Normalization**: You can omit `https://` (e.g. `deepseek-search fetch github.com/astral-sh/uv`).
- **Multi-URL & Pipeline Streaming (`-`)**: Pass multiple URLs directly or `-` to read URLs from `stdin` line-by-line (use `--workers 1..25`, default `5`):
  ```bash
  deepseek-search fetch github.com deepseek.com --format raw
  cat urls.txt | deepseek-search fetch - --format raw --workers 8
  ```
- **Quality Pre-Filtering on Search**: Combine `--min-score 1.5` / `--min-authority 3` with `--fetch-top` or `-f urls | fetch -` to avoid fetching low-signal pages.

---

### 4. Unix Pipeline Composability

The CLI adheres to strict standard stream separation:
- `stdout`: Pure payload data (Markdown text, JSON, or URL list).
- `stderr`: Status spinners, progress diagnostics, and errors.

This guarantees robust Unix pipeline chaining without data corruption:
```bash
# Extract links, filter with grep/awk, then fetch content
deepseek-search search "Python 3.14 GIL" -c 5 -f urls | grep -v "example" | deepseek-search fetch -
```

---

## 🐍 Python SDK Integration

If you need to query in-process within Python:

```python
from deepseek_search_cli import DeepSeekClient

with DeepSeekClient() as client:
    # 1. Search with content
    res = client.search("DeepSeek API", count=5, need_content=True)
    for r in res.results:
        print(f"[{r.rerank_score:.2f}] {r.title} ({r.url})")
        if r.content:
            print(r.content[:200])

    # 2. Concurrent multi-page fetch
    batch = client.fetch_many(["github.com", "deepseek.com"], max_workers=5)
    for url, page in batch:
        if not isinstance(page, Exception):
            print(f"Fetched {url}: {page.title}")
```

---

## ⚙️ Configuration & Auth

1. Check configuration status: `deepseek-search config status`
2. Login / save API Key: `deepseek-search config login "sk-..."` (or interactive masked input)
3. Precedence hierarchy: CLI `--api-key` > `DEEPSEEK_API_KEY` env > Local `.env` > `~/.config/deepseek-search/config.json`.

